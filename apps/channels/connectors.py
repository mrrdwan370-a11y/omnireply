"""Channel connectors built on the official platform APIs.

Each connector declares required credential fields, verifies webhook authenticity, parses inbound
payloads into normalised dicts, sends outbound replies, and implements a REAL test_connection()
that calls the platform. Nothing here pretends to succeed: without credentials the status stays
"not_connected"."""
import hashlib
import hmac
import imaplib
import json
import logging
import smtplib
from email import message_from_bytes
from email.message import EmailMessage
from email.utils import parseaddr

import requests

log = logging.getLogger(__name__)
GRAPH = "https://graph.facebook.com/v20.0"
TIMEOUT = 15


class ConnectorError(Exception):
    pass


class BaseConnector:
    type = ""
    label = ""
    fields = []          # [(key, label, secret?)]
    help_url = ""
    needs_webhook = True

    def __init__(self, channel):
        self.channel = channel
        self.c = channel.creds()

    def missing(self):
        return [k for k, _, _ in self.fields if not self.c.get(k)]

    def test_connection(self):
        """Return (ok, message). Must perform a real call or raise a clear 'missing credentials'."""
        raise NotImplementedError

    def verify_webhook(self, request):
        return True

    def parse_inbound(self, payload):
        return []

    def send(self, conversation, text):
        raise ConnectorError("Sending is not supported on this channel")


def _meta_sig_ok(request, app_secret):
    sig = request.headers.get("X-Hub-Signature-256", "")
    if not app_secret or not sig.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), request.body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig[7:], expected)


class WhatsAppConnector(BaseConnector):
    type, label = "whatsapp", "WhatsApp Business Cloud API"
    fields = [("access_token", "Permanent access token", True), ("phone_number_id", "Phone number ID", False),
              ("app_secret", "App secret (webhook signature)", True)]

    def test_connection(self):
        if self.missing():
            return False, "Missing credentials: " + ", ".join(self.missing())
        r = requests.get(f"{GRAPH}/{self.c['phone_number_id']}", timeout=TIMEOUT,
                         params={"fields": "display_phone_number,verified_name"},
                         headers={"Authorization": f"Bearer {self.c['access_token']}"})
        if r.ok:
            d = r.json()
            return True, f"Connected to {d.get('verified_name', '')} {d.get('display_phone_number', '')}".strip()
        return False, _err(r)

    def verify_webhook(self, request):
        return _meta_sig_ok(request, self.c.get("app_secret"))

    def parse_inbound(self, payload):
        out = []
        for entry in payload.get("entry", []):
            for ch in entry.get("changes", []):
                v = ch.get("value", {})
                names = {c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in v.get("contacts", [])}
                for m in v.get("messages", []):
                    text = (m.get("text") or {}).get("body") or f"[{m.get('type', 'message')}]"
                    out.append({"external_user": m.get("from"), "name": names.get(m.get("from"), ""),
                                "phone": m.get("from"), "text": text, "external_id": m.get("id")})
        return out

    def send(self, conversation, text):
        to = conversation.customer.identity_for("whatsapp")
        if not to:
            raise ConnectorError("Customer has no WhatsApp id")
        r = requests.post(f"{GRAPH}/{self.c['phone_number_id']}/messages", timeout=TIMEOUT,
                          headers={"Authorization": f"Bearer {self.c['access_token']}"},
                          json={"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}})
        if not r.ok:
            raise ConnectorError(_err(r))
        return (r.json().get("messages") or [{}])[0].get("id", "")


class MessengerConnector(BaseConnector):
    type, label = "messenger", "Facebook Messenger"
    fields = [("page_access_token", "Page access token", True), ("app_secret", "App secret", True)]
    platform = "messenger"

    def test_connection(self):
        if self.missing():
            return False, "Missing credentials: " + ", ".join(self.missing())
        r = requests.get(f"{GRAPH}/me", timeout=TIMEOUT, params={"fields": "id,name"},
                         headers={"Authorization": f"Bearer {self.c['page_access_token']}"})
        if r.ok:
            return True, f"Connected to page {r.json().get('name', r.json().get('id'))}"
        return False, _err(r)

    def verify_webhook(self, request):
        return _meta_sig_ok(request, self.c.get("app_secret"))

    def parse_inbound(self, payload):
        out = []
        for entry in payload.get("entry", []):
            for ev in entry.get("messaging", []):
                msg = ev.get("message") or {}
                if msg.get("is_echo") or not (msg.get("text") or msg.get("attachments")):
                    continue
                out.append({"external_user": (ev.get("sender") or {}).get("id"), "name": "",
                            "text": msg.get("text") or "[attachment]", "external_id": msg.get("mid")})
        return out

    def send(self, conversation, text):
        to = conversation.customer.identity_for(self.platform)
        r = requests.post(f"{GRAPH}/me/messages", timeout=TIMEOUT,
                          headers={"Authorization": f"Bearer {self.c['page_access_token']}"},
                          json={"recipient": {"id": to}, "messaging_type": "RESPONSE", "message": {"text": text}})
        if not r.ok:
            raise ConnectorError(_err(r))
        return r.json().get("message_id", "")


class InstagramConnector(MessengerConnector):
    type, label, platform = "instagram", "Instagram Messaging API", "instagram"
    fields = [("page_access_token", "Access token (Instagram-enabled page)", True), ("app_secret", "App secret", True)]

    def test_connection(self):
        if self.missing():
            return False, "Missing credentials: " + ", ".join(self.missing())
        r = requests.get(f"{GRAPH}/me", timeout=TIMEOUT, params={"fields": "id,name,instagram_business_account"},
                         headers={"Authorization": f"Bearer {self.c['page_access_token']}"})
        if r.ok:
            return True, "Token valid for " + str(r.json().get("name", r.json().get("id")))
        return False, _err(r)


class TelegramConnector(BaseConnector):
    type, label = "telegram", "Telegram Bot API"
    fields = [("bot_token", "Bot token (from @BotFather)", True)]

    def _api(self, method, **kw):
        return requests.post(f"https://api.telegram.org/bot{self.c['bot_token']}/{method}", timeout=TIMEOUT, **kw)

    def test_connection(self):
        if self.missing():
            return False, "Missing credentials: bot_token"
        r = self._api("getMe")
        if r.ok and r.json().get("ok"):
            return True, "Connected as @" + r.json()["result"].get("username", "bot")
        return False, _err(r)

    def register_webhook(self, url):
        r = self._api("setWebhook", json={"url": url, "secret_token": self.channel.verify_token[:32]})
        return r.ok and r.json().get("ok"), (r.json().get("description") if r.content else "")

    def verify_webhook(self, request):
        got = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        return hmac.compare_digest(got, self.channel.verify_token[:32])

    def parse_inbound(self, payload):
        m = payload.get("message") or {}
        if not m or not (m.get("text") or m.get("caption")):
            return []
        frm = m.get("from", {})
        name = " ".join(x for x in [frm.get("first_name"), frm.get("last_name")] if x)
        return [{"external_user": str((m.get("chat") or {}).get("id")), "name": name,
                 "text": m.get("text") or m.get("caption"), "external_id": str(m.get("message_id"))}]

    def send(self, conversation, text):
        chat = conversation.customer.identity_for("telegram")
        r = self._api("sendMessage", json={"chat_id": chat, "text": text})
        if not (r.ok and r.json().get("ok")):
            raise ConnectorError(_err(r))
        return str(r.json()["result"]["message_id"])


class WebChatConnector(BaseConnector):
    type, label = "webchat", "Website Live Chat Widget"
    fields = []
    needs_webhook = False

    def test_connection(self):
        return True, "Widget endpoint is served by this app. Embed the snippet on your site to receive chats."

    def send(self, conversation, text):
        return ""   # visitor widget polls for outbound messages; nothing to push


class EmailConnector(BaseConnector):
    type, label = "email", "Email (IMAP + SMTP)"
    needs_webhook = False
    fields = [("imap_host", "IMAP host", False), ("imap_user", "IMAP user", False), ("imap_password", "IMAP password", True),
              ("smtp_host", "SMTP host", False), ("smtp_port", "SMTP port (465 SSL / 587 STARTTLS)", False),
              ("smtp_user", "SMTP user", False), ("smtp_password", "SMTP password", True)]

    def test_connection(self):
        if self.missing():
            return False, "Missing credentials: " + ", ".join(self.missing())
        try:
            m = imaplib.IMAP4_SSL(self.c["imap_host"], timeout=TIMEOUT)
            m.login(self.c["imap_user"], self.c["imap_password"])
            m.logout()
        except Exception as e:
            return False, f"IMAP failed: {e}"
        try:
            s = self._smtp()
            s.quit()
        except Exception as e:
            return False, f"SMTP failed: {e}"
        return True, "IMAP and SMTP login succeeded"

    def _smtp(self):
        port = int(self.c.get("smtp_port") or 465)
        s = smtplib.SMTP_SSL(self.c["smtp_host"], port, timeout=TIMEOUT) if port == 465 \
            else smtplib.SMTP(self.c["smtp_host"], port, timeout=TIMEOUT)
        if port != 465:
            s.starttls()
        s.login(self.c["smtp_user"], self.c["smtp_password"])
        return s

    def poll(self):
        """Fetch UNSEEN messages over IMAP -> normalised dicts (called by `manage.py poll_email`)."""
        out = []
        m = imaplib.IMAP4_SSL(self.c["imap_host"], timeout=TIMEOUT)
        m.login(self.c["imap_user"], self.c["imap_password"])
        m.select("INBOX")
        _, data = m.search(None, "UNSEEN")
        for num in data[0].split()[:50]:
            _, raw = m.fetch(num, "(RFC822)")
            msg = message_from_bytes(raw[0][1])
            name, addr = parseaddr(msg.get("From", ""))
            body = ""
            for part in msg.walk() if msg.is_multipart() else [msg]:
                if part.get_content_type() == "text/plain":
                    body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                    break
            out.append({"external_user": addr.lower(), "name": name, "email": addr.lower(),
                        "text": f"{msg.get('Subject', '')}\n\n{body}".strip(),
                        "external_id": msg.get("Message-ID", ""), "subject": msg.get("Subject", "")})
        m.logout()
        return out

    def send(self, conversation, text):
        to = conversation.customer.email or conversation.customer.identity_for("email")
        em = EmailMessage()
        em["From"], em["To"] = self.c["smtp_user"], to
        em["Subject"] = "Re: " + (conversation.subject or "Your message")
        em.set_content(text)
        s = self._smtp()
        s.send_message(em)
        s.quit()
        return ""


def _err(r):
    try:
        d = r.json()
        e = d.get("error", d)
        return (e.get("message") if isinstance(e, dict) else str(e))[:250]
    except Exception:
        return f"HTTP {r.status_code}"


CONNECTORS = {c.type: c for c in [WhatsAppConnector, MessengerConnector, InstagramConnector,
                                   TelegramConnector, WebChatConnector, EmailConnector]}


def get_connector(channel):
    cls = CONNECTORS.get(channel.type)
    return cls(channel) if cls else None
