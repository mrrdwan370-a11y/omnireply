import json

from django.conf import settings

from apps.accounts.plans import plan_info
from .ar import AR


def common(request):
    m = getattr(request, "membership", None)
    u = request.user
    ctx = {"lang": getattr(request, "lang", "en"), "deployment_mode": settings.DEPLOYMENT_MODE,
           "theme": (u.theme if u.is_authenticated else request.COOKIES.get("theme", "light")) or "light"}
    ctx["dir"] = "rtl" if ctx["lang"] == "ar" else "ltr"
    ctx["i18n_json"] = json.dumps(AR if ctx["lang"] == "ar" else {}, ensure_ascii=False)
    if u.is_authenticated and m:
        ctx.update(membership=m, org=m.organization, perms=sorted(m.perms),
                   plan=plan_info(m.organization.subscription.plan) if hasattr(m.organization, "subscription") else plan_info("free"),
                   my_orgs=u.memberships.filter(is_active=True).select_related("organization"))
    return ctx
