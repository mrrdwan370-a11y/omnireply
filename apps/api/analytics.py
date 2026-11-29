from datetime import timedelta

from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from apps.accounts.models import Membership
from apps.inbox.models import Conversation, Customer, Message
from apps.sales.models import Lead


def kpis(org, days=30):
    now = timezone.now()
    since = now - timedelta(days=days)
    convs = Conversation.objects.filter(organization=org)
    total = convs.count()
    resp = convs.filter(first_response_seconds__isnull=False).aggregate(a=Avg("first_response_seconds"))["a"]
    sat = convs.filter(satisfaction__isnull=False).aggregate(a=Avg("satisfaction"), n=Count("id"))
    won = Lead.objects.filter(organization=org, stage="won").count()
    lost = Lead.objects.filter(organization=org, stage="lost").count()
    leads = Lead.objects.filter(organization=org).count()
    return {
        "total_conversations": total,
        "open_conversations": convs.filter(status="open").count(),
        "unread_conversations": convs.filter(unread_count__gt=0).count(),
        "unread_messages": convs.aggregate(s=Sum("unread_count"))["s"] or 0,
        "active_customers": Customer.objects.filter(organization=org, last_interaction_at__gte=since).count(),
        "ai_handled": convs.filter(Q(ai_handled=True) | Q(messages__sender_type="ai")).distinct().count(),
        "avg_response_minutes": round(resp / 60, 1) if resp is not None else None,
        "csat": round(sat["a"], 2) if sat["a"] is not None else None,
        "csat_responses": sat["n"] if sat["a"] is not None else 0,
        "conversion_rate": round(100 * won / (won + lost), 1) if (won + lost) else None,
        "leads_total": leads, "leads_won": won, "leads_lost": lost,
    }


def charts(org, days=14):
    now = timezone.now()
    since = now - timedelta(days=days - 1)
    by_day = {}
    for r in (Message.objects.filter(organization=org, created_at__gte=since.replace(hour=0, minute=0, second=0))
              .annotate(d=TruncDate("created_at")).values("d", "direction").annotate(n=Count("id"))):
        by_day[(r["d"], r["direction"])] = r["n"]
    labels, inc, out = [], [], []
    for i in range(days):
        d = (since + timedelta(days=i)).date()
        labels.append(d.strftime("%b %d"))
        inc.append(by_day.get((d, "in"), 0))
        out.append(by_day.get((d, "out"), 0))
    ch = list(Conversation.objects.filter(organization=org).values("channel__type").annotate(n=Count("id")).order_by("-n"))
    sent = dict(Conversation.objects.filter(organization=org).exclude(sentiment="").values_list("sentiment").annotate(n=Count("id")))
    agents = []
    for m in Membership.objects.filter(organization=org, is_active=True).select_related("user"):
        qs = Conversation.objects.filter(organization=org, assignee=m.user)
        fr = qs.filter(first_response_seconds__isnull=False).aggregate(a=Avg("first_response_seconds"))["a"]
        agents.append({"name": m.user.display_name, "role": m.role, "assigned": qs.count(),
                       "open": qs.filter(status__in=["open", "pending"]).count(),
                       "resolved": qs.filter(status="resolved").count(),
                       "avg_response_minutes": round(fr / 60, 1) if fr is not None else None})
    stages = []
    for key in ["new", "contacted", "interested", "negotiation", "won", "lost"]:
        qs = Lead.objects.filter(organization=org, stage=key)
        stages.append({"stage": key, "count": qs.count(), "value": float(qs.aggregate(s=Sum("value"))["s"] or 0)})
    return {"labels": labels, "inbound": inc, "outbound": out,
            "channels": [{"type": r["channel__type"], "count": r["n"]} for r in ch],
            "sentiment": {k: sent.get(k, 0) for k in ["positive", "neutral", "negative", "urgent"]},
            "agents": agents, "sales": stages}
