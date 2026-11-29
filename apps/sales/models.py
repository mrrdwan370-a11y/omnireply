from django.conf import settings
from django.db import models
from django.utils import timezone

STAGES = [("new", "New Lead"), ("contacted", "Contacted"), ("interested", "Interested"),
          ("negotiation", "Negotiation"), ("won", "Won"), ("lost", "Lost")]
DEFAULT_PROB = {"new": 10, "contacted": 20, "interested": 40, "negotiation": 65, "won": 100, "lost": 0}


class Lead(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="leads")
    customer = models.ForeignKey("inbox.Customer", on_delete=models.CASCADE, related_name="leads")
    conversation = models.ForeignKey("inbox.Conversation", null=True, blank=True, on_delete=models.SET_NULL)
    title = models.CharField(max_length=200)
    stage = models.CharField(max_length=12, choices=STAGES, default="new")
    value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=3, default="USD")
    source = models.CharField(max_length=24, blank=True)
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    follow_up_date = models.DateField(null=True, blank=True)
    probability = models.PositiveSmallIntegerField(default=10)
    position = models.PositiveIntegerField(default=0)
    lost_reason = models.CharField(max_length=160, blank=True)
    is_demo = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["position", "-created_at"]
        indexes = [models.Index(fields=["organization", "stage"])]

    def save(self, *a, **kw):
        if self.stage in ("won", "lost") and not self.closed_at:
            self.closed_at = timezone.now()
        if self.stage not in ("won", "lost"):
            self.closed_at = None
        super().save(*a, **kw)
