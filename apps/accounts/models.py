import secrets
from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.utils import timezone
from django.utils.text import slugify

ROLES = [("owner", "Business Owner"), ("manager", "Manager"),
         ("support", "Support Agent"), ("sales", "Sales Agent")]

# role -> permission set (Super Admin is platform level: User.is_superuser)
ROLE_PERMS = {
    "owner": {"inbox", "reply", "assign", "crm", "pipeline", "ai", "kb", "kb_manage", "automation",
              "analytics", "team", "channels", "billing", "settings", "audit"},
    "manager": {"inbox", "reply", "assign", "crm", "pipeline", "ai", "kb", "kb_manage", "automation",
                "analytics", "team", "channels", "audit"},
    "support": {"inbox", "reply", "crm", "ai", "kb"},
    "sales": {"inbox", "reply", "crm", "pipeline", "ai", "kb"},
}


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, username=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        extra.update(is_staff=True, is_superuser=True)
        return self.create_user(email, password, **extra)


class User(AbstractUser):
    email = models.EmailField(unique=True)
    language = models.CharField(max_length=2, default="en")
    theme = models.CharField(max_length=5, default="light")
    phone = models.CharField(max_length=40, blank=True)
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = UserManager()

    @property
    def display_name(self):
        return (self.get_full_name() or self.email.split("@")[0]).strip()


class Organization(models.Model):
    name = models.CharField(max_length=160)
    slug = models.SlugField(unique=True, max_length=80)
    industry = models.CharField(max_length=80, blank=True)
    business_info = models.TextField(blank=True, help_text="Used as grounding for AI replies")
    reply_language = models.CharField(max_length=8, default="auto")
    default_style = models.CharField(max_length=20, default="professional")
    timezone = models.CharField(max_length=60, default="UTC")
    is_demo = models.BooleanField(default=False)
    onboarded = models.BooleanField(default=False)
    ai_provider = models.CharField(max_length=24, blank=True, help_text="blank = platform default")
    ai_base_url = models.CharField(max_length=200, blank=True)
    ai_model = models.CharField(max_length=120, blank=True)
    ai_key_enc = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    def save(self, *a, **kw):
        if not self.slug:
            base = slugify(self.name) or "org"
            slug, i = base, 1
            while Organization.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                i += 1
                slug = f"{base}-{i}"
            self.slug = slug
        super().save(*a, **kw)


class Membership(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=10, choices=ROLES, default="support")
    department = models.CharField(max_length=40, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "organization")]

    @property
    def perms(self):
        return ROLE_PERMS.get(self.role, set())


class Invitation(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="invitations")
    email = models.EmailField()
    role = models.CharField(max_length=10, choices=ROLES, default="support")
    token = models.CharField(max_length=64, unique=True, default=secrets.token_urlsafe)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def pending(self):
        return self.accepted_at is None


class Subscription(models.Model):
    organization = models.OneToOneField(Organization, on_delete=models.CASCADE, related_name="subscription")
    plan = models.CharField(max_length=10, default="free")
    status = models.CharField(max_length=12, default="active")
    payment_provider = models.CharField(max_length=24, default="none")
    period_start = models.DateTimeField(default=timezone.now)
    requested_plan = models.CharField(max_length=10, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class BillingRecord(models.Model):
    """Only ever written by a real payment provider integration. Empty until one is connected."""
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="billing_records")
    description = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default="USD")
    provider = models.CharField(max_length=24)
    provider_reference = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)


class UsageRecord(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="usage")
    metric = models.CharField(max_length=24)   # conversations | ai_replies
    period = models.CharField(max_length=7)    # YYYY-MM
    count = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = [("organization", "metric", "period")]


class Notification(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="notifications")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE,
                             related_name="notifications")
    role = models.CharField(max_length=10, blank=True, help_text="deliver to all members with this role")
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    link = models.CharField(max_length=200, blank=True)
    read_by = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="read_notifications")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class AuditLog(models.Model):
    organization = models.ForeignKey(Organization, null=True, on_delete=models.CASCADE, related_name="audit_logs")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=60)
    target = models.CharField(max_length=120, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organization", "-created_at"])]
