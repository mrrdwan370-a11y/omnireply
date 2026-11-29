"""Conversation business logic (kept out of views)."""
import logging

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Membership
from apps.accounts.services import notify, usage_add
from apps.channels.connectors import ConnectorError, get_connector

from .models import Conversation, ConversationAssignment, Customer, CustomerIdentity, Message

log = logging.getLogger(__name__)


def _preview(text):
    return " ".join((text or "").split())[:150]


@transaction.atomic
def get_or_create_customer(org, channel_type, external_id, name="", email="", phone=""):
    ident = CustomerIdentity.objects.filter(organization=org, channel_type=channel_type, external_id=external_id).select_related("customer").first()
    if ident:
        c = ident.customer
        changed = False
        for f, v in (("name", name), ("email", email), ("phone", phone)):
            if v and not getattr(c, f):
                setattr(c, f, v)
                changed = True
        if changed:
            c.save()
        return c, False
    c = None
    if email:
        c = Customer.objects.filter(organization=org, email__iexact=email).first()
    c = c or Customer.objects.create(organization=org, name=name, email=email, phone=phone)
    CustomerIdentity.objects.create(customer=c, organization=org, channel_type=channel_type, external_id=external_id)
    return c, True


@transaction.atomic
def ingest_inbound(channel, ext_user, text, name="", email="", phone="", external_id="", subject="", run_pipeline=True):
    """Store one inbound customer message and run the analysis/automation pipeline."""
    org = channel.organization
    if external_id and Message.objects.filter(organization=org, external_id=external_id, conversation__channel=channel).exists():
        return None  # webhook retry / duplicate delivery
    customer, _ = get_or_create_customer(org, channel.type, ext_user, name=name, email=email, phone=phone)
    conv = Conversation.objects.filter(customer=customer, channel=channel).exclude(status="resolved").first()
    created = conv is None
    if created:
        conv = Conversation.objects.filter(customer=customer, channel=channel, status="resolved").order_by("-last_message_at").first()
        if conv and (timezone.now() - conv.last_message_at).days < 7:
            conv.status, conv.resolved_at, created = "open", None, False   # reopen recent thread
        else:
            conv = Conversation.objects.create(organization=org, customer=customer, channel=channel,
                                               subject=subject or _preview(text)[:80], is_demo=channel.is_demo)
            usage_add(org, "conversations")
            created = True
    msg = Message.objects.create(conversation=conv, organization=org, direction="in", sender_type="customer",
                                 body=text, status="received", external_id=external_id)
    conv.last_message_at, conv.last_message_preview, conv.last_direction = msg.created_at, _preview(text), "in"
    conv.unread_count += 1
    conv.save()
    customer.last_interaction_at = msg.created_at
    customer.save(update_fields=["last_interaction_at"])
    channel.last_inbound_at = msg.created_at
    channel.save(update_fields=["last_inbound_at"])
    if run_pipeline:
        transaction.on_commit(lambda: process_new_message(conv.pk, msg.pk))
    return msg


def process_new_message(conv_id, msg_id):
    from apps.ai.services import analyze_conversation
    from apps.automation.engine import run_triggers
    conv = Conversation.objects.select_related("organization__subscription", "customer", "channel").get(pk=conv_id)
    try:
        analyze_conversation(conv)
    except Exception:
        log.exception("analysis failed")
    conv.refresh_from_db()
    notify_new(conv)
    run_triggers(conv, "new_message")
    if conv.sentiment in ("negative", "urgent"):
        run_triggers(conv, "negative_sentiment")
    if conv.intent in ("order_tracking", "refund_request") or conv.category in ("order", "refund"):
        run_triggers(conv, "order_question")


def notify_new(conv):
    if conv.assignee_id:
        notify(conv.organization, f"New message from {conv.customer.display}", conv.last_message_preview,
               f"/app/inbox/?c={conv.pk}", user=conv.assignee)


def assign(conv, assignee, by=None, reason=""):
    conv.assignee = assignee
    conv.save(update_fields=["assignee"])
    ConversationAssignment.objects.create(conversation=conv, assignee=assignee, assigned_by=by, reason=reason[:120])
    if assignee and assignee != by:
        notify(conv.organization, "Conversation assigned to you", conv.customer.display, f"/app/inbox/?c={conv.pk}", user=assignee)


def least_loaded_agent(org, role=None, department=None):
    qs = Membership.objects.filter(organization=org, is_active=True)
    if role:
        qs = qs.filter(role=role)
    if department:
        qs = qs.filter(department__iexact=department) or Membership.objects.filter(organization=org, is_active=True)
    best, load = None, 10**9
    for m in qs.select_related("user"):
        n = Conversation.objects.filter(organization=org, assignee=m.user, status__in=["open", "pending"]).count()
        if n < load:
            best, load = m.user, n
    return best


def send_message(conv, user, text, sender_type="agent", ai_draft_used=False):
    """Send a reply through the channel's real connector. Never pretends delivery:
    Message.status is sent | local (stored only: demo/not-connected) | failed."""
    ch = conv.channel
    status, ext, err = "local", "", ""
    if ch.type == "webchat":
        status = "sent"
    elif ch.status == "connected" and not ch.is_demo:
        conn = get_connector(ch)
        try:
            ext = conn.send(conv, text) or ""
            status = "sent"
        except ConnectorError as e:
            status, err = "failed", str(e)[:290]
        except Exception as e:  # network etc.
            status, err = "failed", f"{type(e).__name__}: {e}"[:290]
    msg = Message.objects.create(conversation=conv, organization=conv.organization, direction="out",
                                 sender_type=sender_type, author=user if getattr(user, "pk", None) else None,
                                 body=text, status=status, external_id=ext, error=err)
    now = msg.created_at
    conv.last_message_at, conv.last_message_preview, conv.last_direction, conv.unread_count = now, _preview(text), "out", 0
    if sender_type == "ai":
        conv.ai_handled = True
    if not conv.first_response_at and status != "failed":
        conv.first_response_at = now
        first_in = conv.messages.filter(direction="in").order_by("created_at").first()
        if first_in:
            conv.first_response_seconds = max(0, int((now - first_in.created_at).total_seconds()))
    conv.save()
    return msg


def set_status(conv, status):
    conv.status = status
    conv.resolved_at = timezone.now() if status == "resolved" else None
    conv.save(update_fields=["status", "resolved_at"])
    conv.customer.recompute()
