import secrets
from django.db import models
from .crypto import decrypt, encrypt

CHANNEL_TYPES = [("whatsapp", "WhatsApp Business Cloud"), ("messenger", "Facebook Messenger"),
                 ("instagram", "Instagram Messaging"), ("telegram", "Telegram Bot"),
                 ("webchat", "Website Live Chat"), ("email", "Email (IMAP/SMTP)"),
                 ("demo", "Demo (sample data)")]
STATUSES = [("not_connected", "Not connected"), ("connected", "Connected"), ("error", "Error"),
            ("demo", "Demo")]


class Channel(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="channels")
    type = models.CharField(max_length=12, choices=CHANNEL_TYPES)
    name = models.CharField(max_length=80)
    status = models.CharField(max_length=14, choices=STATUSES, default="not_connected")
    webhook_token = models.CharField(max_length=48, unique=True, default=secrets.token_urlsafe)
    verify_token = models.CharField(max_length=48, default=secrets.token_urlsafe)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=300, blank=True)
    last_inbound_at = models.DateTimeField(null=True, blank=True)
    is_demo = models.BooleanField(default=False)
    config = models.JSONField(default=dict, blank=True)  # non-secret settings (e.g. widget colour)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("organization", "type", "is_demo")]

    def __str__(self):
        return f"{self.organization_id}:{self.type}"

    def get_cred(self, key, default=""):
        c = self.credentials.filter(key=key).first()
        return decrypt(c.value_enc) if c else default

    def set_cred(self, key, value):
        enc = encrypt(value)
        c, created = self.credentials.get_or_create(key=key, defaults={"value_enc": enc})
        if not created:
            c.value_enc = enc
            c.save(update_fields=["value_enc", "updated_at"])

    def creds(self):
        return {c.key: decrypt(c.value_enc) for c in self.credentials.all()}


class ChannelCredential(models.Model):
    channel = models.ForeignKey(Channel, on_delete=models.CASCADE, related_name="credentials")
    key = models.CharField(max_length=40)
    value_enc = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("channel", "key")]
