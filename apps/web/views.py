import json
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db.models import Count, Sum
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import ROLE_PERMS, ROLES, Invitation, Membership, Organization, Subscription, User
from apps.accounts.permissions import require_perm
from apps.accounts.plans import PLANS, PLAN_ORDER
from apps.accounts.services import audit, create_organization, org_plan, usage_get
from apps.ai.models import KnowledgeDocument
from apps.automation.engine import ACTION_TYPES, run_unanswered_sweep, seed_default_automations
from apps.automation.models import TRIGGERS
from apps.api import analytics
from apps.channels.connectors import CONNECTORS
from apps.channels.models import Channel
from apps.common import rate_limited
from apps.inbox.models import Conversation, Customer
from apps.sales.models import STAGES

from . import demo
from .i18n import SUPPORTED


def landing(request):
    return render(request, "web/landing.html", {"plans": [(k, PLANS[k]) for k in PLAN_ORDER]})


def set_lang(request, code):
    if code in SUPPORTED:
        request.session["lang"] = code
        if request.user.is_authenticated:
            request.user.language = code
            request.user.save(update_fields=["language"])
    nxt = request.GET.get("next", "/")
    r = redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "/")
    r.set_cookie("lang", code, max_age=31536000)
    return r


@require_POST
@login_required
def prefs(request):
    d = json.loads(request.body or b"{}")
    if d.get("theme") in ("light", "dark"):
        request.user.theme = d["theme"]
        request.user.save(update_fields=["theme"])
    return JsonResponse({"ok": True})


def login_view(request):
    if request.user.is_authenticated:
        return redirect("/app/dashboard/")
    err = ""
    if request.method == "POST":
        if rate_limited(request, "login", 10):
            err = "Too many attempts. Try again in a minute."
        else:
            u = authenticate(request, username=request.POST.get("email", "").strip().lower(), password=request.POST.get("password", ""))
            if u and u.is_active:
                login(request, u)
                nxt = request.GET.get("next", "/app/dashboard/")
                return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "/app/dashboard/")
            err = "Invalid email or password."
    return render(request, "web/login.html", {"error": err})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("/")


def register(request):
    err, form = "", {}
    if request.method == "POST":
        form = request.POST
        email, pw = form.get("email", "").strip().lower(), form.get("password", "")
        name, biz = form.get("name", "").strip(), form.get("business", "").strip()
        if rate_limited(request, "register", 8, 600):
            err = "Too many sign-ups from this address. Try again later."
        elif not (email and name and biz):
            err = "Please fill in all fields."
        elif User.objects.filter(email=email).exists():
            err = "An account with this email already exists."
        else:
            try:
                validate_password(pw)
            except ValidationError as e:
                err = " ".join(e.messages)
        if not err:
            u = User.objects.create_user(email, pw, first_name=name, language=request.lang)
            org = create_organization(u, biz)
            seed_default_automations(org, u)
            audit(org, u, "org.created", org.pk, request=request)
            login(request, u)
            return redirect("/app/onboarding/")
    return render(request, "web/register.html", {"error": err, "form": form})


def try_demo(request):
    """Create a fresh, isolated demo workspace (sample data, clearly labelled) and sign the visitor in."""
    if rate_limited(request, "demo", 6, 600):
        return HttpResponse("Too many demo sessions from this address. Try again in a few minutes.", status=429)
    demo.purge_old_demos()
    tag = secrets.token_hex(4)
    u = User.objects.create_user(f"demo-{tag}@demo.omnireply.invalid", secrets.token_urlsafe(24), first_name="Demo Owner", language=request.lang)
    org = create_organization(u, "Nile Gadgets (demo)", industry="E-commerce", demo=True)
    org.onboarded = True
    org.business_info = demo.BUSINESS_INFO
    org.save()
    demo.load(org, u)
    login(request, u)
    return redirect("/app/dashboard/")


def accept_invite(request, token):
    inv = get_object_or_404(Invitation, token=token, accepted_at__isnull=True)
    err = ""
    if request.method == "POST":
        pw, name = request.POST.get("password", ""), request.POST.get("name", "").strip()
        try:
            validate_password(pw)
        except ValidationError as e:
            err = " ".join(e.messages)
        if not err:
            u = User.objects.filter(email=inv.email.lower()).first()
            if u and not u.check_password(pw):
                err = "An account with this email exists; enter its password."
            else:
                u = u or User.objects.create_user(inv.email, pw, first_name=name or inv.email.split("@")[0], language=request.lang)
                Membership.objects.get_or_create(user=u, organization=inv.organization, defaults={"role": inv.role})
                inv.accepted_at = timezone.now()
                inv.save()
                audit(inv.organization, u, "member.joined", u.email, request=request)
                login(request, u)
                return redirect("/app/dashboard/")
    return render(request, "web/accept_invite.html", {"inv": inv, "error": err})


# ---------------- app pages ----------------
def _org_gate(request):
    return request.user.is_authenticated and not request.membership


@login_required
def onboarding(request):
    if not request.membership:
        org = create_organization(request.user, request.user.display_name + "'s business")
        return redirect("/app/onboarding/")
    org = request.org
    if request.method == "POST" and request.membership.role in ("owner", "manager"):
        org.name = request.POST.get("name", org.name)[:160]
        org.industry = request.POST.get("industry", "")[:80]
        org.business_info = request.POST.get("business_info", "")[:4000]
        org.onboarded = True
        org.save()
        if request.POST.get("demo") == "1":
            demo.load(org, request.user, mark_demo=True)
        if request.POST.get("webchat") == "1":
            ch, _ = Channel.objects.get_or_create(organization=org, type="webchat", defaults={"name": "Website chat", "status": "connected"})
        audit(org, request.user, "org.onboarded", org.pk, request=request)
        return redirect("/app/dashboard/")
    return render(request, "web/onboarding.html")


@require_perm("inbox")
def dashboard(request):
    org = request.org
    run_unanswered_sweep(org)   # lazy sweep: no scheduler needed on free hosting
    k = analytics.kpis(org)
    return render(request, "web/dashboard.html", {"k": k, "has_data": k["total_conversations"] > 0,
                  "recent": Conversation.objects.filter(organization=org).select_related("customer", "channel")[:6],
                  "channels_connected": Channel.objects.filter(organization=org, status__in=["connected"]).count()})


@require_perm("inbox")
def inbox(request):
    ms = Membership.objects.filter(organization=request.org, is_active=True).select_related("user")
    return render(request, "web/inbox.html", {"members": ms, "members_json": json.dumps([{"id": m.user_id, "name": m.user.display_name} for m in ms]).replace("<", "\\u003c")})


@require_perm("crm")
def customers(request):
    return render(request, "web/customers.html", {"segments": ["new", "returning", "vip", "potential", "inactive"]})


@require_perm("crm")
def customer_detail(request, pk):
    c = get_object_or_404(Customer, pk=pk, organization=request.org)
    return render(request, "web/customer_detail.html", {"c": c})


@require_perm("pipeline")
def pipeline(request):
    return render(request, "web/pipeline.html", {"stages": STAGES, "members": Membership.objects.filter(organization=request.org, is_active=True).select_related("user"),
                                                  "customers": Customer.objects.filter(organization=request.org).order_by("name")[:300]})


@require_perm("ai")
def assistant(request):
    from apps.ai.providers import get_provider
    p = get_provider(request.org)
    return render(request, "web/assistant.html", {"engine": p.label if p else None, "kb_count": KnowledgeDocument.objects.filter(organization=request.org, status="ready").count()})


@require_perm("kb")
def knowledge(request):
    return render(request, "web/knowledge.html")


@require_perm("automation")
def automations(request):
    return render(request, "web/automations.html", {"triggers": TRIGGERS, "actions": ACTION_TYPES, "triggers_json": json.dumps(dict(TRIGGERS))})


@require_perm("inbox")
def analytics_page(request):
    return render(request, "web/analytics.html", {"k": analytics.kpis(request.org)})


@require_perm("team")
def team(request):
    return render(request, "web/team.html", {"roles": ROLES, "roles_json": json.dumps(dict(ROLES)), "usage": {"used": Membership.objects.filter(organization=request.org, is_active=True).count(), "limit": org_plan(request.org)["users"]}})


@require_perm("channels")
def channels(request):
    return render(request, "web/channels.html")


@require_perm("billing")
def billing(request):
    org = request.org
    sub = org.subscription
    if request.method == "POST":
        want = request.POST.get("plan")
        if want in PLANS and want != sub.plan:
            sub.requested_plan = want
            sub.save(update_fields=["requested_plan"])
            audit(org, request.user, "plan.upgrade_requested", want, request=request)
            messages.info(request, "Upgrade request recorded. No payment provider is connected yet, so nothing was charged and the plan has not changed.")
        return redirect("/app/billing/")
    return render(request, "web/billing.html", {"plans": [(k, PLANS[k]) for k in PLAN_ORDER], "sub": sub, "records": org.billing_records.all()[:20],
                  "usage": {"conversations": usage_get(org, "conversations"), "ai_replies": usage_get(org, "ai_replies")}, "limits": org_plan(org)})


@require_perm(None)
def settings_page(request):
    org, ok = request.org, False
    if request.method == "POST":
        f = request.POST.get("form")
        if f == "profile":
            request.user.first_name = request.POST.get("name", "")[:60]
            request.user.phone = request.POST.get("phone", "")[:40]
            request.user.save()
            ok = True
        elif f == "password":
            if request.user.check_password(request.POST.get("old", "")):
                try:
                    validate_password(request.POST.get("new", ""), request.user)
                    request.user.set_password(request.POST["new"])
                    request.user.save()
                    login(request, request.user)
                    audit(org, request.user, "password.changed", request=request)
                    ok = True
                except ValidationError as e:
                    messages.error(request, " ".join(e.messages))
            else:
                messages.error(request, "Current password is incorrect.")
        elif f == "business" and "settings" in request.membership.perms:
            org.name = request.POST.get("name", org.name)[:160]
            org.industry = request.POST.get("industry", "")[:80]
            org.business_info = request.POST.get("business_info", "")[:4000]
            org.default_style = request.POST.get("default_style", "professional")
            org.save()
            audit(org, request.user, "org.updated", org.pk, request=request)
            ok = True
        elif f == "ai" and "settings" in request.membership.perms:
            from apps.channels.crypto import encrypt
            org.ai_provider = request.POST.get("ai_provider", "")
            org.ai_base_url, org.ai_model = request.POST.get("ai_base_url", "")[:200], request.POST.get("ai_model", "")[:120]
            if request.POST.get("ai_key"):
                org.ai_key_enc = encrypt(request.POST["ai_key"])
            org.save()
            audit(org, request.user, "org.ai_settings_updated", org.pk, request=request)
            ok = True
        elif f == "demo_remove" and "settings" in request.membership.perms:
            demo.remove(org)
            ok = True
        elif f == "demo_load" and "settings" in request.membership.perms:
            demo.load(org, request.user, mark_demo=True)
            ok = True
    from apps.ai.providers import get_provider
    p = get_provider(org)
    return render(request, "web/settings.html", {"ok": ok, "engine": p.label if p else None, "has_demo_data": Conversation.objects.filter(organization=org, is_demo=True).exists(),
                                                   "key_set": bool(org.ai_key_enc), "platform_key": bool(settings.AI_API_KEY)})


@login_required
def switch_org(request, mid):
    m = get_object_or_404(Membership, pk=mid, user=request.user, is_active=True)
    request.session["membership_id"] = m.pk
    return redirect("/app/dashboard/")


@login_required
def super_admin(request):
    if not request.user.is_superuser:
        return render(request, "web/forbidden.html", status=403)
    if request.method == "POST":
        org = get_object_or_404(Organization, pk=request.POST.get("org"))
        plan = request.POST.get("plan")
        if plan in PLANS:
            sub, _ = Subscription.objects.get_or_create(organization=org)
            sub.plan, sub.requested_plan = plan, ""
            sub.save()
            audit(org, request.user, "plan.set_by_admin", plan, request=request)
        return redirect("/app/admin/")
    orgs = (Organization.objects.filter(is_demo=False).select_related("subscription")
            .annotate(users=Count("memberships", distinct=True), convs=Count("conversations", distinct=True)).order_by("-created_at")[:100])
    stats = {"orgs": Organization.objects.filter(is_demo=False).count(), "demo_orgs": Organization.objects.filter(is_demo=True).count(),
             "users": User.objects.exclude(email__endswith="@demo.omnireply.invalid").count(),
             "conversations": Conversation.objects.filter(is_demo=False).count()}
    from apps.accounts.models import AuditLog
    return render(request, "web/admin.html", {"orgs": orgs, "stats": stats, "stats_items": [("Organisations", stats["orgs"]), ("Demo sandboxes", stats["demo_orgs"]), ("Users", stats["users"]), ("Conversations", stats["conversations"])], "plans": PLAN_ORDER, "logs": AuditLog.objects.select_related("organization", "actor")[:30]})


API_DOCS = [
    ("POST", "/api/v1/auth/token/", "Obtain an API token. Body: email, password. Use header Authorization: Token <token>."),
    ("GET", "/api/v1/me/", "Current user, organisation, role and permissions."),
    ("GET", "/api/v1/conversations/", "List conversations. Filters: status, channel, unread=1, assignee=me|none|<id>, priority, sentiment, label, q."),
    ("GET", "/api/v1/conversations/{id}/", "Conversation with messages, notes, AI analysis, customer, orders and leads."),
    ("GET", "/api/v1/conversations/poll/?since={message_id}", "Near-real-time change feed for the inbox."),
    ("POST", "/api/v1/conversations/{id}/reply/", "Send a reply (multipart: text, files). Delivery status is sent | local | failed."),
    ("POST", "/api/v1/conversations/{id}/assign|status|priority|labels|note|analyze|suggest/", "Assignment, resolve/reopen, priority, labels, internal notes, AI analysis, AI reply drafts."),
    ("GET/POST/PATCH/DELETE", "/api/v1/customers/", "CRM customers. Extra: /{id}/history/, /{id}/tag/."),
    ("GET/POST/PATCH", "/api/v1/orders/", "Orders used for order lookups and lifetime value."),
    ("GET/POST/PATCH/DELETE", "/api/v1/leads/", "Sales pipeline leads. POST /{id}/move/ {stage, position}."),
    ("GET/DELETE", "/api/v1/knowledge/", "Knowledge documents. POST /upload/ (file or text), POST /ask/ {question}."),
    ("GET/POST/PATCH/DELETE", "/api/v1/automations/", "Workflows. GET /executions/ for the run log."),
    ("GET", "/api/v1/channels/", "Channel status and webhook URLs. POST /{type}/ save credentials, PUT /{type}/ test connection, DELETE /{type}/ disconnect."),
    ("GET/PATCH", "/api/v1/team/members/", "Members and roles. /team/invitations/ for invites."),
    ("GET", "/api/v1/analytics/", "KPIs and chart series."),
    ("GET", "/api/v1/usage/", "Plan usage and limits."),
    ("GET", "/api/v1/audit-logs/", "Audit trail (owners and managers)."),
    ("POST", "/api/v1/ai/analyze-text/", "Classify/sentiment/intent for arbitrary text."),
    ("GET/POST", "/webhooks/{whatsapp|messenger|instagram|telegram}/{token}/", "Inbound channel webhooks. Meta signatures (X-Hub-Signature-256) and Telegram secret tokens are verified; invalid requests get 403."),
    ("GET/POST", "/webhooks/widget/{token}.js | /send/ | /poll/", "Website live chat widget (embed the script tag shown on the Channels page)."),
]


def api_docs(request):
    return render(request, "web/api_docs.html", {"endpoints": API_DOCS})


def health(request):
    return JsonResponse({"status": "ok", "mode": settings.DEPLOYMENT_MODE})
