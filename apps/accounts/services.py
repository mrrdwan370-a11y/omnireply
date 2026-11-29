from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import (AuditLog, Membership, Notification, Organization, Subscription, UsageRecord)
from .plans import plan_info


def audit(org, actor, action, target="", detail=None, request=None):
    ip = None
    if request is not None:
        ip = (request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
              or request.META.get("REMOTE_ADDR") or None)
    try:
        AuditLog.objects.create(organization=org, actor=actor if getattr(actor, "pk", None) else None,
                                action=action, target=str(target)[:120], detail=detail or {}, ip=ip)
    except Exception:
        pass


def notify(org, title, body="", link="", user=None, role=""):
    return Notification.objects.create(organization=org, user=user, role=role, title=title[:200],
                                       body=body, link=link)


def period_now():
    return timezone.now().strftime("%Y-%m")


def usage_get(org, metric):
    r = UsageRecord.objects.filter(organization=org, metric=metric, period=period_now()).first()
    return r.count if r else 0


def usage_add(org, metric, n=1):
    rec, _ = UsageRecord.objects.get_or_create(organization=org, metric=metric, period=period_now())
    UsageRecord.objects.filter(pk=rec.pk).update(count=F("count") + n)


def org_plan(org):
    sub = getattr(org, "subscription", None)
    return plan_info(sub.plan if sub else "free")


def can_use(org, feature):
    return feature in org_plan(org)["features"]


def within_limit(org, metric):
    """metric: conversations | ai_replies. Demo orgs are never limited."""
    if org.is_demo:
        return True
    return usage_get(org, metric) < org_plan(org)[metric]


@transaction.atomic
def create_organization(owner, name, industry="", demo=False):
    org = Organization.objects.create(name=name, industry=industry, is_demo=demo)
    Membership.objects.create(user=owner, organization=org, role="owner")
    Subscription.objects.create(organization=org, plan="pro" if demo else "free")
    return org
