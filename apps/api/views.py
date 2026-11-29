import logging
import secrets

from django.conf import settings
from django.contrib.auth import authenticate
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import mixins, status as http, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.models import AuditLog, Invitation, Membership, Notification, ROLES
from apps.accounts.permissions import OrgPermission
from apps.accounts.plans import PLANS
from apps.accounts.services import audit, can_use, notify, org_plan, usage_get
from apps.ai import rag
from apps.ai import services as ai
from apps.ai.models import AIAnalysis, KnowledgeDocument
from apps.automation.engine import ACTION_TYPES
from apps.automation.models import Automation, AutomationExecution
from apps.channels.connectors import CONNECTORS, get_connector
from apps.channels.crypto import mask
from apps.channels.models import Channel
from apps.inbox import services as inbox
from apps.inbox.models import Conversation, Customer, InternalNote, Message, Order, Tag, ConversationTag, Attachment
from apps.sales.models import DEFAULT_PROB, Lead

from . import analytics
from .serializers import *  # noqa

log = logging.getLogger(__name__)


class OrgViewSet(viewsets.GenericViewSet):
    """Tenant isolation: every queryset is filtered to request.org; creates stamp organization."""
    permission_classes = [OrgPermission]
    required_perm = "inbox"
    model = None

    def get_queryset(self):
        return self.model.objects.filter(organization=self.request.org).order_by("-id")

    def perform_create(self, serializer):
        serializer.save(organization=self.request.org)

    def need(self, perm):
        if perm not in self.request.membership.perms:
            raise PermissionDenied("Your role does not allow this action")


# ---------- auth ----------
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def obtain_token(request):
    from apps.common import rate_limited
    if rate_limited(request, "token", 10):
        return Response({"detail": "Too many attempts"}, status=429)
    u = authenticate(request, username=request.data.get("email", "").lower(), password=request.data.get("password", ""))
    if not u:
        return Response({"detail": "Invalid credentials"}, status=401)
    t, _ = Token.objects.get_or_create(user=u)
    return Response({"token": t.key})
obtain_token.throttle_scope = "public"


class MeView(APIView):
    def get(self, request):
        m = request.membership
        return Response({"email": request.user.email, "name": request.user.display_name, "language": request.user.language,
                         "organization": m.organization.name if m else None, "role": m.role if m else None,
                         "permissions": sorted(m.perms) if m else [], "demo_org": bool(m and m.organization.is_demo),
                         "plan": org_plan(m.organization)["name"] if m else None})


# ---------- inbox ----------
class ConversationViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, OrgViewSet):
    model = Conversation
    required_perm = "inbox"
    serializer_class = ConversationListS

    def get_queryset(self):
        qs = (Conversation.objects.filter(organization=self.request.org)
              .select_related("customer", "channel", "assignee").prefetch_related("tags"))
        p = self.request.query_params
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        if p.get("channel"):
            qs = qs.filter(channel__type=p["channel"])
        if p.get("unread") in ("1", "true"):
            qs = qs.filter(unread_count__gt=0)
        if p.get("assignee") == "me":
            qs = qs.filter(assignee=self.request.user)
        elif p.get("assignee") == "none":
            qs = qs.filter(assignee__isnull=True)
        elif p.get("assignee"):
            qs = qs.filter(assignee_id=p["assignee"])
        if p.get("priority"):
            qs = qs.filter(priority=p["priority"])
        if p.get("sentiment"):
            qs = qs.filter(sentiment=p["sentiment"])
        if p.get("label"):
            qs = qs.filter(tags__id=p["label"])
        if p.get("q"):
            q = p["q"]
            qs = qs.filter(Q(customer__name__icontains=q) | Q(customer__email__icontains=q) | Q(customer__phone__icontains=q)
                           | Q(subject__icontains=q) | Q(messages__body__icontains=q)).distinct()
        return qs

    def retrieve(self, request, *a, **kw):
        conv = self.get_object()
        d = ConversationListS(conv).data
        c = conv.customer
        d["messages"] = MessageS(conv.messages.prefetch_related("attachments").select_related("author"), many=True).data
        d["notes"] = NoteS(conv.notes.select_related("author"), many=True).data
        an = conv.analyses.first()
        d["analysis"] = ({"category": an.category, "sentiment": an.sentiment, "intent": an.intent, "summary": an.summary,
                          "suggestions": an.suggestions, "engine": an.provider, "at": an.created_at} if an else None)
        d["customer_detail"] = CustomerS(c).data
        d["customer_detail"]["conversation_count"] = c.conversations.count()
        d["customer_orders"] = OrderS(c.orders.all()[:5], many=True).data
        d["customer_leads"] = LeadS(c.leads.all()[:5], many=True).data
        d["channel_status"] = {"type": conv.channel.type, "status": conv.channel.status, "demo": conv.channel.is_demo}
        d["tags_all"] = TagS(Tag.objects.filter(organization=request.org), many=True).data
        if conv.unread_count:
            conv.unread_count = 0
            conv.save(update_fields=["unread_count"])
        return Response(d)

    @action(detail=False, methods=["get"])
    def poll(self, request):
        """Near-real-time updates: client polls with the newest message id it has seen."""
        since = int(request.query_params.get("since", 0) or 0)
        newest = Message.objects.filter(organization=request.org).order_by("-id").values_list("id", flat=True).first() or 0
        changed = Message.objects.filter(organization=request.org, id__gt=since).values_list("conversation_id", flat=True).distinct()[:50]
        return Response({"newest": newest, "conversations": list(changed),
                         "unread": Conversation.objects.filter(organization=request.org, unread_count__gt=0).count()})

    @action(detail=True, methods=["post"])
    def reply(self, request, pk=None):
        self.need("reply")
        conv = self.get_object()
        text = (request.data.get("text") or "").strip()
        if not text and not request.FILES:
            raise ValidationError("Message is empty")
        msg = inbox.send_message(conv, request.user, text[:4000])
        for f in request.FILES.getlist("files")[:5]:
            if f.size > settings.MAX_UPLOAD_BYTES:
                raise ValidationError("File too large (8 MB max)")
            Attachment.objects.create(message=msg, file=f, name=f.name[:200], size=f.size, content_type=(f.content_type or "")[:80])
        audit(request.org, request.user, "message.sent", conv.pk, {"status": msg.status}, request)
        if conv.status == "resolved":
            inbox.set_status(conv, "open")
        return Response(MessageS(msg).data, status=201)

    @action(detail=True, methods=["post"])
    def note(self, request, pk=None):
        conv = self.get_object()
        body = (request.data.get("body") or "").strip()
        if not body:
            raise ValidationError("Note is empty")
        n = InternalNote.objects.create(conversation=conv, author=request.user, body=body[:4000])
        return Response(NoteS(n).data, status=201)

    @action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        self.need("reply")
        conv = self.get_object()
        uid = request.data.get("user")
        if uid and "assign" not in request.membership.perms and str(uid) != str(request.user.pk):
            raise PermissionDenied("You can only assign conversations to yourself")
        m = Membership.objects.filter(organization=request.org, user_id=uid, is_active=True).select_related("user").first() if uid else None
        if uid and not m:
            raise ValidationError("User is not in this organisation")
        inbox.assign(conv, m.user if m else None, by=request.user)
        audit(request.org, request.user, "conversation.assigned", conv.pk, {"to": m.user.email if m else None}, request)
        return Response({"assignee": conv.assignee_id})

    @action(detail=True, methods=["post"])
    def status(self, request, pk=None):
        self.need("reply")
        conv = self.get_object()
        s = request.data.get("status")
        if s not in ("open", "pending", "resolved"):
            raise ValidationError("Invalid status")
        inbox.set_status(conv, s)
        audit(request.org, request.user, f"conversation.{s}", conv.pk, request=request)
        return Response({"status": s})

    @action(detail=True, methods=["post"])
    def priority(self, request, pk=None):
        self.need("reply")
        conv = self.get_object()
        if request.data.get("priority") not in ("low", "normal", "high", "urgent"):
            raise ValidationError("Invalid priority")
        conv.priority = request.data["priority"]
        conv.save(update_fields=["priority"])
        return Response({"priority": conv.priority})

    @action(detail=True, methods=["post"])
    def labels(self, request, pk=None):
        self.need("reply")
        conv = self.get_object()
        name = (request.data.get("name") or "").strip()[:40]
        if not name:
            raise ValidationError("Label name required")
        tag, _ = Tag.objects.get_or_create(organization=request.org, name=name)
        if request.data.get("remove"):
            ConversationTag.objects.filter(conversation=conv, tag=tag).delete()
        else:
            ConversationTag.objects.get_or_create(conversation=conv, tag=tag)
        return Response(TagS(conv.tags.all(), many=True).data)

    @action(detail=True, methods=["post"])
    def analyze(self, request, pk=None):
        if "ai" not in request.membership.perms:
            raise PermissionDenied()
        conv = self.get_object()
        a = ai.analyze_conversation(conv)
        return Response({"category": a.category, "sentiment": a.sentiment, "intent": a.intent, "summary": a.summary, "engine": a.provider})

    @action(detail=True, methods=["post"])
    def suggest(self, request, pk=None):
        if "ai" not in request.membership.perms:
            raise PermissionDenied()
        conv = self.get_object()
        if not conv.analyses.exists():
            ai.analyze_conversation(conv)
        return Response(ai.suggest_replies(conv))

    @action(detail=True, methods=["post"])
    def satisfaction(self, request, pk=None):
        conv = self.get_object()
        try:
            v = int(request.data.get("score"))
        except (TypeError, ValueError):
            raise ValidationError("score 1-5")
        if not 1 <= v <= 5:
            raise ValidationError("score 1-5")
        conv.satisfaction = v
        conv.save(update_fields=["satisfaction"])
        return Response({"satisfaction": v})

    @action(detail=False, methods=["post"])
    def start(self, request):
        """Agent starts a conversation with an existing customer on a chosen channel (stored; delivery follows channel state)."""
        self.need("reply")
        cust = Customer.objects.filter(organization=request.org, pk=request.data.get("customer")).first()
        ch = Channel.objects.filter(organization=request.org, pk=request.data.get("channel")).first()
        if not cust or not ch:
            raise ValidationError("customer and channel required")
        conv = Conversation.objects.create(organization=request.org, customer=cust, channel=ch, subject=str(request.data.get("subject", ""))[:200], is_demo=ch.is_demo)
        return Response(ConversationListS(conv).data, status=201)


# ---------- CRM ----------
class CustomerViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                      mixins.DestroyModelMixin, OrgViewSet):
    model = Customer
    required_perm = "crm"
    serializer_class = CustomerS

    def get_queryset(self):
        qs = Customer.objects.filter(organization=self.request.org).annotate(conversation_count=Count("conversations")).prefetch_related("tags")
        p = self.request.query_params
        if p.get("segment"):
            qs = qs.filter(segment=p["segment"])
        if p.get("q"):
            qs = qs.filter(Q(name__icontains=p["q"]) | Q(email__icontains=p["q"]) | Q(phone__icontains=p["q"]))
        return qs.order_by("-last_interaction_at", "-id")

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        c = self.get_object()
        return Response({"customer": CustomerS(c).data,
                         "orders": OrderS(c.orders.all(), many=True).data,
                         "conversations": ConversationListS(c.conversations.select_related("channel", "customer"), many=True).data,
                         "leads": LeadS(c.leads.all(), many=True).data})

    @action(detail=True, methods=["post"])
    def tag(self, request, pk=None):
        c = self.get_object()
        name = (request.data.get("name") or "").strip()[:40]
        tag, _ = Tag.objects.get_or_create(organization=request.org, name=name)
        c.tags.remove(tag) if request.data.get("remove") else c.tags.add(tag)
        return Response(TagS(c.tags.all(), many=True).data)

    def perform_destroy(self, inst):
        audit(self.request.org, self.request.user, "customer.deleted", inst.pk, request=self.request)
        inst.delete()


class OrderViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin, OrgViewSet):
    model = Order
    required_perm = "crm"
    serializer_class = OrderS

    def perform_create(self, s):
        o = s.save(organization=self.request.org)
        if o.customer.organization_id != self.request.org.pk:
            raise PermissionDenied()
        o.customer.recompute()

    def get_queryset(self):
        qs = Order.objects.filter(organization=self.request.org)
        if self.request.query_params.get("customer"):
            qs = qs.filter(customer_id=self.request.query_params["customer"])
        return qs


# ---------- pipeline ----------
class LeadViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                  mixins.DestroyModelMixin, OrgViewSet):
    model = Lead
    required_perm = "pipeline"
    serializer_class = LeadS

    def get_queryset(self):
        return Lead.objects.filter(organization=self.request.org).select_related("customer", "assignee").order_by("position", "-id")

    def _check(self, s):
        c = s.validated_data.get("customer")
        if c and c.organization_id != self.request.org.pk:
            raise PermissionDenied("Customer belongs to another organisation")
        a = s.validated_data.get("assignee")
        if a and not Membership.objects.filter(organization=self.request.org, user=a).exists():
            raise ValidationError("Assignee is not in this organisation")

    def perform_create(self, s):
        self._check(s)
        stage = s.validated_data.get("stage", "new")
        s.save(organization=self.request.org, probability=s.validated_data.get("probability", DEFAULT_PROB[stage]))

    def perform_update(self, s):
        self._check(s)
        s.save()
        s.instance.customer.recompute()

    @action(detail=True, methods=["post"])
    def move(self, request, pk=None):
        lead = self.get_object()
        st = request.data.get("stage")
        if st not in DEFAULT_PROB:
            raise ValidationError("Invalid stage")
        if st != lead.stage:
            lead.stage = st
            lead.probability = DEFAULT_PROB[st]
        lead.position = int(request.data.get("position", 0) or 0)
        if st == "lost":
            lead.lost_reason = str(request.data.get("lost_reason", lead.lost_reason))[:160]
        lead.save()
        lead.customer.recompute()
        audit(request.org, request.user, "lead.moved", lead.pk, {"stage": st}, request)
        return Response(LeadS(lead).data)


# ---------- knowledge base ----------
class DocViewSet(mixins.ListModelMixin, mixins.DestroyModelMixin, OrgViewSet):
    model = KnowledgeDocument
    required_perm = "kb"
    serializer_class = DocS

    def destroy(self, request, *a, **kw):
        self.need("kb_manage")
        return super().destroy(request, *a, **kw)

    @action(detail=False, methods=["post"])
    def upload(self, request):
        self.need("kb_manage")
        if not (request.org.is_demo or can_use(request.org, "knowledge_base")):
            raise PermissionDenied("Knowledge base is not included in your plan")
        title = (request.data.get("title") or "").strip()
        f = request.FILES.get("file")
        text = (request.data.get("text") or "").strip()
        if not f and not text:
            raise ValidationError("Provide a file or text")
        kind = request.data.get("kind", "")
        if f:
            if f.size > settings.MAX_UPLOAD_BYTES:
                raise ValidationError("File too large (8 MB max)")
            ext = f.name.rsplit(".", 1)[-1].lower()
            kind = {"pdf": "pdf", "docx": "docx", "txt": "txt", "md": "txt", "csv": "catalog", "json": "catalog"}.get(ext)
            if not kind:
                raise ValidationError("Supported: PDF, DOCX, TXT, MD, CSV")
        else:
            kind = kind if kind in ("faq", "catalog", "txt") else "faq"
        doc = KnowledgeDocument.objects.create(organization=request.org, title=title or (f.name if f else "FAQ"), kind=kind, **({"file": f} if f else {}))
        try:
            body = rag.extract_text(doc.file.open("rb") if f else None, kind) if f else text
            rag.ingest(doc, body)
        except Exception as e:
            log.exception("kb ingest failed")
            doc.status, doc.error = "failed", f"{type(e).__name__}: {e}"[:290]
            doc.save()
        audit(request.org, request.user, "kb.uploaded", doc.pk, {"status": doc.status}, request)
        return Response(DocS(doc).data, status=201)

    @action(detail=False, methods=["post"])
    def ask(self, request):
        q = (request.data.get("question") or "").strip()
        if not q:
            raise ValidationError("question required")
        return Response(ai.kb_answer(request.org, q))


class AITextView(APIView):
    permission_classes = [OrgPermission]
    """AI assistant playground: analyse arbitrary text (not stored)."""
    def post(self, request):
        if "ai" not in request.membership.perms:
            raise PermissionDenied()
        from apps.ai import nlp
        t = (request.data.get("text") or "").strip()[:2000]
        if not t:
            raise ValidationError("text required")
        return Response({"category": nlp.classify_category(t), "sentiment": nlp.sentiment(t), "intent": nlp.detect_intent(t),
                         "language": nlp.detect_lang(t), "engine": ai.HEURISTIC_LABEL})


# ---------- automations ----------
class AutomationViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin, OrgViewSet):
    model = Automation
    required_perm = "automation"
    serializer_class = AutomationS

    def _validate(self, s):
        for a in s.validated_data.get("actions", []):
            if a.get("type") not in ACTION_TYPES:
                raise ValidationError(f"Unknown action {a.get('type')}")

    def perform_create(self, s):
        self._validate(s)
        org = self.request.org
        lim = org_plan(org)["automations"]
        if not org.is_demo and Automation.objects.filter(organization=org).count() >= lim:
            raise PermissionDenied("Automation limit reached for your plan. Upgrade to add more.")
        s.save(organization=org, created_by=self.request.user)
        audit(org, self.request.user, "automation.created", s.instance.pk, request=self.request)

    def perform_update(self, s):
        self._validate(s)
        old = s.instance.allow_external_send
        s.save()
        if s.instance.allow_external_send != old:
            audit(self.request.org, self.request.user, "automation.external_send_" + ("enabled" if s.instance.allow_external_send else "disabled"), s.instance.pk, request=self.request)

    @action(detail=False, methods=["get"])
    def executions(self, request):
        qs = AutomationExecution.objects.filter(organization=request.org).select_related("automation")[:50]
        return Response(ExecutionS(qs, many=True).data)

    @action(detail=False, methods=["get"])
    def meta(self, request):
        return Response({"actions": ACTION_TYPES})


# ---------- channels ----------
class ChannelView(APIView):
    permission_classes = [OrgPermission]
    def _need(self, request):
        if "channels" not in request.membership.perms:
            raise PermissionDenied()

    def get(self, request):
        out = []
        for t, cls in CONNECTORS.items():
            ch = (Channel.objects.filter(organization=request.org, type=t) if request.org.is_demo else Channel.objects.filter(organization=request.org, type=t, is_demo=False)).order_by("is_demo").first()
            fields = [{"key": k, "label": l, "secret": s, "value": (mask(ch.get_cred(k)) if (ch and s) else (ch.get_cred(k) if ch else "")), "set": bool(ch and ch.get_cred(k))}
                      for k, l, s in cls.fields]
            out.append({"type": t, "label": cls.label, "needs_webhook": cls.needs_webhook, "fields": fields,
                        "status": ch.status if ch else "not_connected", "last_error": ch.last_error if ch else "",
                        "last_checked_at": ch.last_checked_at if ch else None,
                        "webhook_url": f"{settings.PUBLIC_BASE_URL}/webhooks/{t}/{ch.webhook_token}/" if ch and cls.needs_webhook else "",
                        "verify_token": ch.verify_token if ch and t in ("whatsapp", "messenger", "instagram") else "",
                        "widget_snippet": f'<script src="{settings.PUBLIC_BASE_URL}/webhooks/widget/{ch.webhook_token}.js" async></script>' if ch and t == "webchat" else "",
                        "demo": bool(ch and ch.is_demo)})
        return Response(out)

    def post(self, request, ctype):
        """Save credentials: body {fields: {key: value}} (blank value = keep existing)."""
        self._need(request)
        if ctype not in CONNECTORS:
            raise ValidationError("Unknown channel")
        org = request.org
        ch = Channel.objects.filter(organization=org, type=ctype, is_demo=False).first()
        created = ch is None
        if created:
            if org.is_demo and ctype != "webchat":
                raise ValidationError("Demo workspaces cannot store real credentials. Register your own workspace to connect channels.")
            ch = Channel.objects.create(organization=org, type=ctype, name=CONNECTORS[ctype].label)
        if created and not org.is_demo and Channel.objects.filter(organization=org, is_demo=False).count() > org_plan(org)["channels"]:
            ch.delete()
            raise PermissionDenied("Channel limit reached for your plan")
        if ch.is_demo:
            raise ValidationError("This is a demo channel; it has no credentials")
        for k, v in (request.data.get("fields") or {}).items():
            if k in [f[0] for f in CONNECTORS[ctype].fields] and str(v).strip():
                ch.set_cred(k, str(v).strip())
        if ctype == "webchat":
            ch.config = {"color": request.data.get("color", ch.config.get("color", "#4f46e5")), "title": request.data.get("title", ch.config.get("title", ""))}
            ch.status = "connected"
        ch.save()
        audit(org, request.user, "channel.credentials_saved", ctype, request=request)
        return Response({"ok": True})

    def put(self, request, ctype):
        """Test connection (real API call)."""
        self._need(request)
        ch = (Channel.objects.filter(organization=request.org, type=ctype) if request.org.is_demo else Channel.objects.filter(organization=request.org, type=ctype, is_demo=False)).order_by("is_demo").first()
        if not ch:
            raise ValidationError("Save credentials first")
        if ch.is_demo:
            return Response({"ok": False, "message": "Demo channel: nothing to test"})
        conn = get_connector(ch)
        try:
            ok, msg = conn.test_connection()
        except Exception as e:
            ok, msg = False, f"{type(e).__name__}: {e}"
        ch.status = "connected" if ok else ("not_connected" if conn.missing() else "error")
        ch.last_checked_at, ch.last_error = timezone.now(), "" if ok else msg[:290]
        ch.save()
        extra = ""
        if ok and ctype == "telegram":
            ok2, m2 = conn.register_webhook(f"{settings.PUBLIC_BASE_URL}/webhooks/telegram/{ch.webhook_token}/")
            extra = " Webhook registered." if ok2 else f" Webhook registration failed: {m2}"
        audit(request.org, request.user, "channel.tested", ctype, {"ok": ok}, request)
        return Response({"ok": ok, "message": msg + extra, "status": ch.status})

    def delete(self, request, ctype):
        self._need(request)
        ch = Channel.objects.filter(organization=request.org, type=ctype, is_demo=False).first()
        if ch:
            ch.credentials.all().delete()
            ch.status, ch.last_error = "not_connected", ""
            ch.save()
            audit(request.org, request.user, "channel.disconnected", ctype, request=request)
        return Response(status=204)


# ---------- team ----------
class MemberViewSet(mixins.ListModelMixin, mixins.UpdateModelMixin, OrgViewSet):
    model = Membership
    required_perm = "team"
    serializer_class = MemberS

    def get_queryset(self):
        return (Membership.objects.filter(organization=self.request.org).select_related("user")
                .annotate(open_conversations=Count("user__assigned_conversations", filter=Q(user__assigned_conversations__organization=self.request.org, user__assigned_conversations__status__in=["open", "pending"]))).order_by("id"))

    def perform_update(self, s):
        m = s.instance
        new_role = s.validated_data.get("role", m.role)
        if m.role == "owner" and (new_role != "owner" or not s.validated_data.get("is_active", True)):
            if Membership.objects.filter(organization=self.request.org, role="owner", is_active=True).count() <= 1:
                raise ValidationError("An organisation needs at least one active owner")
        if new_role == "owner" and self.request.membership.role != "owner":
            raise PermissionDenied("Only an owner can grant the owner role")
        s.save()
        audit(self.request.org, self.request.user, "member.updated", m.user.email, {"role": new_role}, self.request)


class InviteViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin, OrgViewSet):
    model = Invitation
    required_perm = "team"
    serializer_class = InviteS

    def get_queryset(self):
        return Invitation.objects.filter(organization=self.request.org, accepted_at__isnull=True)

    def perform_create(self, s):
        org = self.request.org
        used = Membership.objects.filter(organization=org, is_active=True).count() + self.get_queryset().count()
        if used >= org_plan(org)["users"] and not org.is_demo:
            raise PermissionDenied("User limit reached for your plan. Upgrade to invite more people.")
        if s.validated_data["role"] == "owner" and self.request.membership.role != "owner":
            raise PermissionDenied()
        s.save(organization=org, invited_by=self.request.user)
        audit(org, self.request.user, "member.invited", s.validated_data["email"], request=self.request)


# ---------- misc ----------
class NotificationView(APIView):
    permission_classes = [OrgPermission]
    def get(self, request):
        qs = Notification.objects.filter(organization=request.org).filter(Q(user=request.user) | Q(role=request.membership.role) | Q(user__isnull=True, role=""))[:30]
        read = set(request.user.read_notifications.values_list("id", flat=True))
        data = NotificationS(qs, many=True).data
        for d in data:
            d["read"] = d["id"] in read
        return Response({"results": data, "unread": sum(1 for d in data if not d["read"])})

    def post(self, request):
        for n in Notification.objects.filter(organization=request.org).filter(Q(user=request.user) | Q(role=request.membership.role) | Q(user__isnull=True, role=""))[:50]:
            n.read_by.add(request.user)
        return Response({"ok": True})


class AnalyticsView(APIView):
    permission_classes = [OrgPermission]
    def get(self, request):
        if "analytics" not in request.membership.perms and "inbox" not in request.membership.perms:
            raise PermissionDenied()
        days = min(int(request.query_params.get("days", 14) or 14), 90)
        return Response({"kpis": analytics.kpis(request.org), "charts": analytics.charts(request.org, days)})


class AuditView(mixins.ListModelMixin, OrgViewSet):
    model = AuditLog
    required_perm = "audit"
    serializer_class = AuditS


class UsageView(APIView):
    permission_classes = [OrgPermission]
    def get(self, request):
        org = request.org
        p = org_plan(org)
        return Response({"plan": p["name"],
                         "usage": {"conversations": {"used": usage_get(org, "conversations"), "limit": p["conversations"]},
                                   "ai_replies": {"used": usage_get(org, "ai_replies"), "limit": p["ai_replies"]},
                                   "users": {"used": Membership.objects.filter(organization=org, is_active=True).count(), "limit": p["users"]}}})
