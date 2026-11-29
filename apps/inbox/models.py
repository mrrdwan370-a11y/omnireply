from django.conf import settings
from django.db import models
from django.utils import timezone

SEGMENTS = [("new", "New"), ("returning", "Returning"), ("vip", "VIP"), ("potential", "Potential"), ("inactive", "Inactive")]
STATUS = [("open", "Open"), ("pending", "Pending"), ("resolved", "Resolved")]
PRIORITY = [("low", "Low"), ("normal", "Normal"), ("high", "High"), ("urgent", "Urgent")]


class Tag(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="tags")
    name = models.CharField(max_length=40)
    color = models.CharField(max_length=9, default="#6366f1")

    class Meta:
        unique_together = [("organization", "name")]

    def __str__(self):
        return self.name


class Customer(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="customers")
    name = models.CharField(max_length=160, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    country = models.CharField(max_length=60, blank=True)
    type = models.CharField(max_length=12, default="individual")
    segment = models.CharField(max_length=10, choices=SEGMENTS, default="new")
    tags = models.ManyToManyField(Tag, blank=True, related_name="customers")
    notes = models.TextField(blank=True)
    lifetime_value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    last_interaction_at = models.DateTimeField(null=True, blank=True)
    is_demo = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["organization", "segment"]), models.Index(fields=["organization", "email"])]

    @property
    def display(self):
        return self.name or self.email or self.phone or f"Visitor #{self.pk}"

    def identity_for(self, channel_type):
        i = self.identities.filter(channel_type=channel_type).first()
        return i.external_id if i else ""

    def recompute(self):
        """Recompute LTV and segment from real order/conversation records."""
        from django.db.models import Sum
        total = self.orders.exclude(status__in=["cancelled", "refunded"]).aggregate(s=Sum("total"))["s"] or 0
        self.lifetime_value = total
        convs = self.conversations.count()
        last = self.last_interaction_at
        if total >= 5000:
            self.segment = "vip"
        elif last and (timezone.now() - last).days > 60:
            self.segment = "inactive"
        elif self.orders.exists():
            self.segment = "returning"
        elif self.leads.filter(stage__in=["interested", "negotiation"]).exists():
            self.segment = "potential"
        elif convs <= 1:
            self.segment = "new"
        else:
            self.segment = "returning"
        self.save(update_fields=["lifetime_value", "segment"])


class CustomerIdentity(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="identities")
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE)
    channel_type = models.CharField(max_length=12)
    external_id = models.CharField(max_length=160)

    class Meta:
        unique_together = [("organization", "channel_type", "external_id")]


class Order(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="orders")
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="orders")
    number = models.CharField(max_length=40)
    status = models.CharField(max_length=16, default="processing")  # processing/shipped/delivered/cancelled/refunded
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=3, default="USD")
    items = models.JSONField(default=list, blank=True)
    tracking = models.CharField(max_length=80, blank=True)
    placed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = [("organization", "number")]
        ordering = ["-placed_at"]


class Conversation(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="conversations")
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="conversations")
    channel = models.ForeignKey("channels.Channel", on_delete=models.CASCADE, related_name="conversations")
    subject = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default="open")
    priority = models.CharField(max_length=8, choices=PRIORITY, default="normal")
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="assigned_conversations")
    department = models.CharField(max_length=40, blank=True)
    tags = models.ManyToManyField(Tag, through="ConversationTag", blank=True, related_name="conversations")
    unread_count = models.PositiveIntegerField(default=0)
    last_message_at = models.DateTimeField(default=timezone.now)
    last_message_preview = models.CharField(max_length=160, blank=True)
    last_direction = models.CharField(max_length=3, default="in")
    first_response_at = models.DateTimeField(null=True, blank=True)
    first_response_seconds = models.PositiveIntegerField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    ai_handled = models.BooleanField(default=False)
    category = models.CharField(max_length=20, blank=True)
    sentiment = models.CharField(max_length=10, blank=True)
    intent = models.CharField(max_length=24, blank=True)
    satisfaction = models.PositiveSmallIntegerField(null=True, blank=True)
    is_demo = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-last_message_at"]
        indexes = [models.Index(fields=["organization", "status", "-last_message_at"]),
                   models.Index(fields=["organization", "assignee"])]


class ConversationTag(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE)
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE)

    class Meta:
        unique_together = [("conversation", "tag")]


class Message(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE)
    direction = models.CharField(max_length=3, default="in")  # in / out
    sender_type = models.CharField(max_length=10, default="customer")  # customer/agent/ai/system
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    body = models.TextField()
    status = models.CharField(max_length=10, default="received")  # received/sent/failed/local
    external_id = models.CharField(max_length=160, blank=True)
    error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["conversation", "created_at"])]


class Attachment(models.Model):
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField(upload_to="attachments/%Y/%m/")
    name = models.CharField(max_length=200)
    size = models.PositiveIntegerField(default=0)
    content_type = models.CharField(max_length=80, blank=True)


class InternalNote(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class ConversationAssignment(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="assignments")
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    reason = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
