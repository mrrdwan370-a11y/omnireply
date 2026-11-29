"""Workflow engine. Actions are internal by default. `send_reply` is the only action that can contact a
customer, and it is blocked unless the automation has allow_external_send=True, the channel is really
connected (not demo), the reply is KB/order-grounded, and the customer's last inbound is inside the
channel's messaging window (24h for WhatsApp/Messenger/Instagram)."""
import logging
from datetime import timedelta

from django.utils import timezone

from apps.accounts.services import can_use, notify
from apps.ai import services as ai
from apps.inbox import services as inbox
from apps.inbox.models import Conversation, Tag, ConversationTag
from apps.sales.models import DEFAULT_PROB, Lead

from .models import Automation, AutomationExecution

log = logging.getLogger(__name__)
WINDOW_HOURS = {"whatsapp": 24, "messenger": 24, "instagram": 24}
PRIO = ["low", "normal", "high", "urgent"]
ACTION_TYPES = ["classify", "set_priority", "assign_department", "assign_agent", "notify", "add_tag",
                "suggest_reply", "create_lead", "internal_reminder", "send_reply"]


def _matches(auto, conv):
    c = auto.conditions or {}
    if c.get("channel") and c["channel"] != conv.channel.type:
        return False
    if c.get("category") and c["category"] != conv.category:
        return False
    return True


def run_triggers(conv, trigger):
    org = conv.organization
    if not (org.is_demo or can_use(org, "automations")):
        return []
    results = []
    for auto in Automation.objects.filter(organization=org, trigger=trigger, enabled=True):
        if _matches(auto, conv):
            results.append(execute(auto, conv))
    return results


def execute(auto, conv):
    log_, status = [], "ok"
    for act in auto.actions or []:
        t = act.get("type")
        try:
            log_.append(f"{t}: " + _do(auto, conv, t, act))
        except Exception as e:
            log.exception("automation action failed")
            log_.append(f"{t}: FAILED ({e})")
            status = "partial"
    auto.run_count += 1
    auto.save(update_fields=["run_count"])
    return AutomationExecution.objects.create(automation=auto, organization=conv.organization, conversation=conv, status=status, log=log_)


def _do(auto, conv, t, a):
    org = conv.organization
    if t == "classify":
        r = ai.analyze_conversation(conv)
        return f"{r.category}/{r.sentiment}/{r.intent}"
    if t == "set_priority":
        v = a.get("value", "high")
        if v == "raise":
            v = PRIO[min(PRIO.index(conv.priority) + 1, 3)]
        conv.priority = v
        conv.save(update_fields=["priority"])
        return f"priority -> {v}"
    if t == "assign_department":
        conv.department = a.get("value", "")
        conv.save(update_fields=["department"])
        u = inbox.least_loaded_agent(org, department=conv.department) if a.get("auto_assign") else None
        if u and not conv.assignee_id:
            inbox.assign(conv, u, reason=f"automation: {auto.name}")
        return f"department -> {conv.department}" + (f", assigned {u.display_name}" if u else "")
    if t == "assign_agent":
        if conv.assignee_id:
            return "already assigned"
        u = inbox.least_loaded_agent(org, role=a.get("role"))
        if u:
            inbox.assign(conv, u, reason=f"automation: {auto.name}")
            return f"assigned {u.display_name}"
        return "no agent available"
    if t == "notify":
        notify(org, a.get("title") or f"Automation: {auto.name}", f"{conv.customer.display}: {conv.last_message_preview}",
               f"/app/inbox/?c={conv.pk}", role=a.get("role", "manager"))
        return f"notified {a.get('role', 'manager')}"
    if t == "add_tag":
        tag, _ = Tag.objects.get_or_create(organization=org, name=a.get("value", "auto")[:40])
        ConversationTag.objects.get_or_create(conversation=conv, tag=tag)
        return f"tag {tag.name}"
    if t == "suggest_reply":
        r = ai.suggest_replies(conv)
        return f"{len(r['suggestions'])} draft(s) stored for human review"
    if t == "create_lead":
        if conv.category != "sales" and conv.intent != "purchase_inquiry":
            return "skipped (not a sales conversation)"
        lead, created = Lead.objects.get_or_create(organization=org, customer=conv.customer, conversation=conv,
                                                   defaults={"title": f"Lead: {conv.customer.display}", "source": conv.channel.type,
                                                             "probability": DEFAULT_PROB["new"], "is_demo": conv.is_demo})
        return "lead created" if created else "lead exists"
    if t == "internal_reminder":
        notify(org, a.get("title") or "Reminder: conversation needs a reply", conv.customer.display,
               f"/app/inbox/?c={conv.pk}", user=conv.assignee, role="" if conv.assignee_id else "manager")
        return "internal reminder created"
    if t == "send_reply":
        return _send_reply(auto, conv, a)
    return "unknown action ignored"


def _send_reply(auto, conv, a):
    ch = conv.channel
    if not auto.allow_external_send:
        return "BLOCKED: external sending not enabled for this automation"
    if ch.is_demo or ch.status != "connected":
        return "BLOCKED: channel is not really connected"
    hours = WINDOW_HOURS.get(ch.type)
    last_in = conv.messages.filter(direction="in").order_by("-created_at").first()
    if not last_in:
        return "BLOCKED: no inbound customer message (no consent to contact)"
    if hours and timezone.now() - last_in.created_at > timedelta(hours=hours):
        return f"BLOCKED: outside the {hours}h messaging window"
    r = ai.suggest_replies(conv, styles=(a.get("style", "professional"),))
    s = r["suggestions"][0]
    if not s["grounded"] or s["needs_human"]:
        return "BLOCKED: no grounded answer available, left for a human"
    inbox.send_message(conv, None, s["text"], sender_type="ai")
    return "reply sent"


def run_unanswered_sweep(org=None):
    """Call periodically (cron / Celery beat / lazily from dashboard)."""
    n = 0
    for auto in Automation.objects.filter(trigger="unanswered", enabled=True):
        if org and auto.organization_id != org.pk:
            continue
        mins = int((auto.conditions or {}).get("unanswered_minutes", 60))
        cutoff = timezone.now() - timedelta(minutes=mins)
        convs = Conversation.objects.filter(organization=auto.organization, status="open", last_direction="in",
                                            last_message_at__lte=cutoff, is_demo=False).select_related("customer", "channel", "organization__subscription")
        for conv in convs[:50]:
            if AutomationExecution.objects.filter(automation=auto, conversation=conv, created_at__gte=conv.last_message_at).exists():
                continue
            if _matches(auto, conv):
                execute(auto, conv)
                n += 1
    return n


DEFAULT_AUTOMATIONS = [
    ("New message: classify, route and draft", "new_message", {}, [{"type": "classify"}, {"type": "assign_agent", "role": "support"}, {"type": "suggest_reply"}]),
    ("Order question: look up order and draft reply", "order_question", {}, [{"type": "add_tag", "value": "order"}, {"type": "suggest_reply"}]),
    ("Negative sentiment: escalate", "negative_sentiment", {}, [{"type": "set_priority", "value": "high"}, {"type": "notify", "role": "manager", "title": "Unhappy customer, review needed"}]),
    ("Unanswered for 60 min: remind", "unanswered", {"unanswered_minutes": 60}, [{"type": "internal_reminder"}]),
    ("Sales inquiry: create lead", "new_message", {"category": "sales"}, [{"type": "create_lead"}]),
]


def seed_default_automations(org, user=None):
    for name, trig, cond, acts in DEFAULT_AUTOMATIONS:
        Automation.objects.get_or_create(organization=org, name=name, defaults={"trigger": trig, "conditions": cond, "actions": acts, "created_by": user})
