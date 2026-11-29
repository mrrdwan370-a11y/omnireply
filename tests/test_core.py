import hashlib
import hmac
import json

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from apps.accounts.models import Membership, User
from apps.accounts.services import create_organization
from apps.ai import nlp, rag
from apps.ai import services as ai
from apps.ai.models import KnowledgeDocument
from apps.automation.engine import execute
from apps.automation.models import Automation
from apps.channels.models import Channel
from apps.inbox.models import Conversation, Customer, Message
from apps.inbox.services import ingest_inbound, send_message


def make_org(email, name="Acme", demo=False, plan=None):
    u = User.objects.create_user(email, "pw-12345-x", first_name=email.split("@")[0])
    org = create_organization(u, name, demo=demo)
    if plan:
        org.subscription.plan = plan
        org.subscription.save()
    return u, org


def login(email):
    c = Client()
    assert c.login(username=email, password="pw-12345-x")
    return c


class TenantIsolation(TestCase):
    def setUp(self):
        self.ua, self.a = make_org("a@x.com", "A", plan="pro")
        self.ub, self.b = make_org("b@x.com", "B", plan="pro")
        self.ch_a = Channel.objects.create(organization=self.a, type="webchat", name="w", status="connected")
        ingest_inbound(self.ch_a, "v123456", "hello there", run_pipeline=False)

    def test_other_tenant_cannot_see_or_touch(self):
        cb = login("b@x.com")
        self.assertEqual(cb.get("/api/v1/conversations/").json()["count"], 0)
        conv = Conversation.objects.get()
        self.assertEqual(cb.get(f"/api/v1/conversations/{conv.pk}/").status_code, 404)
        self.assertEqual(cb.post(f"/api/v1/conversations/{conv.pk}/reply/", {"text": "x"}).status_code, 404)
        self.assertEqual(cb.get("/api/v1/customers/").json()["count"], 0)
        ca = login("a@x.com")
        self.assertEqual(ca.get("/api/v1/conversations/").json()["count"], 1)

    def test_cannot_attach_foreign_customer_to_lead(self):
        cust = Customer.objects.get()
        cb = login("b@x.com")
        r = cb.post("/api/v1/leads/", json.dumps({"customer": cust.pk, "title": "x"}), content_type="application/json")
        self.assertIn(r.status_code, (400, 403))


class RBAC(TestCase):
    def test_support_cannot_open_team_or_billing(self):
        u, org = make_org("o@x.com", plan="pro")
        s = User.objects.create_user("s@x.com", "pw-12345-x")
        Membership.objects.create(user=s, organization=org, role="support")
        c = login("s@x.com")
        self.assertEqual(c.get("/app/team/").status_code, 403)
        self.assertEqual(c.get("/app/billing/").status_code, 403)
        self.assertEqual(c.get("/api/v1/team/members/").status_code, 403)
        self.assertEqual(c.get("/app/inbox/").status_code, 200)
        self.assertEqual(login("o@x.com").get("/app/team/").status_code, 200)

    def test_anonymous_redirected(self):
        self.assertEqual(Client().get("/app/inbox/").status_code, 302)
        self.assertEqual(Client().get("/api/v1/conversations/").status_code, 403)


class Webhooks(TestCase):
    def setUp(self):
        self.u, self.org = make_org("w@x.com", plan="pro")
        self.ch = Channel.objects.create(organization=self.org, type="whatsapp", name="wa")
        self.ch.set_cred("app_secret", "s3cret")
        self.ch.set_cred("access_token", "tok")
        self.ch.set_cred("phone_number_id", "123")
        self.url = f"/webhooks/whatsapp/{self.ch.webhook_token}/"
        self.body = json.dumps({"entry": [{"changes": [{"value": {"contacts": [{"wa_id": "2010", "profile": {"name": "Sam"}}],
                    "messages": [{"from": "2010", "id": "wamid.1", "type": "text", "text": {"body": "hi"}}]}}]}]}).encode()

    def sig(self, body, secret="s3cret"):
        return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    def test_unsigned_rejected(self):
        self.assertEqual(Client().post(self.url, self.body, content_type="application/json").status_code, 403)
        self.assertEqual(Client().post(self.url, self.body, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=self.sig(self.body, "bad")).status_code, 403)
        self.assertEqual(Message.objects.count(), 0)

    def test_signed_accepted_and_deduplicated(self):
        for _ in range(2):
            r = Client().post(self.url, self.body, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=self.sig(self.body))
            self.assertEqual(r.status_code, 200)
        self.assertEqual(Message.objects.filter(direction="in").count(), 1)
        self.assertEqual(Customer.objects.get().name, "Sam")

    def test_verification_handshake(self):
        ok = Client().get(self.url, {"hub.mode": "subscribe", "hub.verify_token": self.ch.verify_token, "hub.challenge": "42"})
        self.assertEqual(ok.content, b"42")
        self.assertEqual(Client().get(self.url, {"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "42"}).status_code, 403)

    def test_credentials_encrypted_at_rest(self):
        self.assertNotIn("s3cret", self.ch.credentials.get(key="app_secret").value_enc)
        self.assertEqual(self.ch.get_cred("app_secret"), "s3cret")

    def test_test_connection_without_credentials_is_not_connected(self):
        u, org = make_org("n@x.com", plan="pro")
        c = login("n@x.com")
        c.post("/api/v1/channels/telegram/", json.dumps({"fields": {}}), content_type="application/json")
        r = c.put("/api/v1/channels/telegram/").json()
        self.assertFalse(r["ok"])
        self.assertEqual(Channel.objects.get(organization=org, type="telegram").status, "not_connected")


class WebChat(TestCase):
    def test_widget_roundtrip(self):
        u, org = make_org("c@x.com", plan="pro")
        ch = Channel.objects.create(organization=org, type="webchat", name="w", status="connected")
        c = Client()
        r = c.post(f"/webhooks/widget/{ch.webhook_token}/send/", json.dumps({"visitor": "abc12345", "text": "Hello"}), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        conv = Conversation.objects.get()
        send_message(conv, u, "Hi, how can I help?")
        polled = c.get(f"/webhooks/widget/{ch.webhook_token}/poll/?visitor=abc12345&after=0").json()["messages"]
        self.assertEqual([m["text"] for m in polled], ["Hi, how can I help?"])
        self.assertEqual(Client().get(f"/webhooks/widget/{ch.webhook_token}.js").status_code, 200)


class Honesty(TestCase):
    def setUp(self):
        self.u, self.org = make_org("h@x.com", plan="pro")
        self.ch = Channel.objects.create(organization=self.org, type="whatsapp", name="wa", status="not_connected")

    def test_reply_on_unconnected_channel_is_never_marked_sent(self):
        ingest_inbound(self.ch, "20100", "hello", run_pipeline=False)
        conv = Conversation.objects.get()
        m = send_message(conv, self.u, "answer")
        self.assertEqual(m.status, "local")

    def test_ai_says_it_does_not_know(self):
        ingest_inbound(self.ch, "20100", "Do you sell yachts in Dubai?", run_pipeline=False)
        conv = Conversation.objects.get()
        ai.analyze_conversation(conv, use_llm=False)
        out = ai.suggest_replies(conv)["suggestions"]
        self.assertTrue(all(s["needs_human"] and not s["grounded"] for s in out))
        self.assertEqual(ai.kb_answer(self.org, "yachts?")["grounded"], False)

    def test_ai_grounded_when_kb_has_answer(self):
        doc = KnowledgeDocument.objects.create(organization=self.org, title="Policy", kind="faq")
        rag.ingest(doc, "Return policy\nYou can return any unused product within 14 days of delivery for a full refund.")
        ingest_inbound(self.ch, "20100", "What is your return policy for unused products?", run_pipeline=False)
        conv = Conversation.objects.get()
        ai.analyze_conversation(conv, use_llm=False)
        s = ai.suggest_replies(conv)["suggestions"][0]
        self.assertTrue(s["grounded"])
        self.assertIn("14 days", s["text"])

    def test_automation_cannot_send_unless_enabled_and_connected(self):
        ingest_inbound(self.ch, "20100", "What is your return policy?", run_pipeline=False)
        conv = Conversation.objects.get()
        a = Automation.objects.create(organization=self.org, name="auto", trigger="new_message", actions=[{"type": "send_reply"}])
        ex = execute(a, conv)
        self.assertIn("BLOCKED", ex.log[0])
        a.allow_external_send = True
        a.save()
        ex = execute(a, conv)
        self.assertIn("BLOCKED", ex.log[0])      # channel still not connected
        self.assertEqual(Message.objects.filter(direction="out").count(), 0)

    def test_demo_channels_never_send(self):
        ch = Channel.objects.create(organization=self.org, type="telegram", name="t", status="demo", is_demo=True)
        ingest_inbound(ch, "1", "hi", run_pipeline=False)
        m = send_message(Conversation.objects.get(channel=ch), self.u, "x")
        self.assertEqual(m.status, "local")


class NLPAndRAG(TestCase):
    def test_arabic_classification(self):
        self.assertEqual(nlp.classify_category("عايز استرجاع فلوسي"), "refund")
        self.assertEqual(nlp.detect_intent("كم سعر الشاحن؟"), "purchase_inquiry")
        self.assertEqual(nlp.sentiment("الخدمة وحشة ومتاخر جدا"), "negative")
        self.assertEqual(nlp.detect_lang("مرحبا كيف حالك"), "ar")
        self.assertEqual(nlp.find_order_number("my order #NG-10482 is late"), "NG-10482")

    def test_rag_retrieval_arabic(self):
        u, org = make_org("r@x.com")
        doc = KnowledgeDocument.objects.create(organization=org, title="AR", kind="faq")
        rag.ingest(doc, "الشحن\nالشحن العادي داخل مصر من 2 إلى 4 أيام عمل بتكلفة 60 جنيه.\n\nالضمان\nجميع الأجهزة عليها ضمان 12 شهراً.")
        hits = rag.search(org, "كم تكلفة الشحن؟")
        self.assertTrue(hits and "60" in hits[0][1].text)
        self.assertEqual(rag.search(org, "هل تبيعون سيارات؟"), [])

    def test_kb_isolated_between_orgs(self):
        u1, o1 = make_org("k1@x.com")
        u2, o2 = make_org("k2@x.com")
        doc = KnowledgeDocument.objects.create(organization=o1, title="x", kind="faq")
        rag.ingest(doc, "Secret refund window is 99 days for platinum members.")
        self.assertTrue(rag.search(o1, "refund window platinum"))
        self.assertEqual(rag.search(o2, "refund window platinum"), [])


class PlansAndAudit(TestCase):
    def test_user_limit_enforced_on_free_plan(self):
        u, org = make_org("f@x.com")      # free plan: 1 user, owner counts
        c = login("f@x.com")
        r = c.post("/api/v1/team/invitations/", json.dumps({"email": "n@x.com", "role": "support"}), content_type="application/json")
        self.assertEqual(r.status_code, 403)

    def test_automation_limit_free(self):
        u, org = make_org("g@x.com")
        r = login("g@x.com").post("/api/v1/automations/", json.dumps({"name": "x", "trigger": "new_message", "actions": []}), content_type="application/json")
        self.assertEqual(r.status_code, 403)

    def test_upgrade_request_does_not_change_plan(self):
        u, org = make_org("p@x.com")
        login("p@x.com").post("/app/billing/", {"plan": "business"})
        org.subscription.refresh_from_db()
        self.assertEqual(org.subscription.plan, "free")
        self.assertEqual(org.subscription.requested_plan, "business")

    def test_registration_login_and_audit(self):
        c = Client()
        r = c.post("/register/", {"name": "Z", "business": "Zed", "email": "z@x.com", "password": "Str0ng-pass-99"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(c.get("/app/dashboard/").status_code, 200)
        self.assertEqual(c.get("/api/v1/audit-logs/").json()["count"] >= 1, True)

    def test_kb_upload_txt(self):
        u, org = make_org("t@x.com", plan="pro")
        c = login("t@x.com")
        f = SimpleUploadedFile("faq.txt", b"Opening hours\nWe are open 9am to 9pm every day except Friday.", content_type="text/plain")
        r = c.post("/api/v1/knowledge/upload/", {"file": f, "title": "Hours"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["status"], "ready")
