from django.conf import settings
from django.db import models

TRIGGERS = [("new_message", "New customer message"), ("negative_sentiment", "Negative or urgent sentiment"),
            ("order_question", "Order question"), ("unanswered", "Conversation unanswered")]


class Automation(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="automations")
    name = models.CharField(max_length=120)
    trigger = models.CharField(max_length=24, choices=TRIGGERS)
    conditions = models.JSONField(default=dict, blank=True)   # e.g. {"channel": "whatsapp", "unanswered_minutes": 60}
    actions = models.JSONField(default=list, blank=True)      # [{"type": "set_priority", "value": "high"}, ...]
    enabled = models.BooleanField(default=True)
    allow_external_send = models.BooleanField(default=False,
        help_text="Must be explicitly enabled before any action may send a message to a customer")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    run_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)


class AutomationExecution(models.Model):
    automation = models.ForeignKey(Automation, on_delete=models.CASCADE, related_name="executions")
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE)
    conversation = models.ForeignKey("inbox.Conversation", null=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=10, default="ok")   # ok / partial / failed / skipped
    log = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
