from rest_framework import serializers

from apps.accounts.models import Invitation, Membership, Notification, AuditLog
from apps.ai.models import KnowledgeDocument
from apps.automation.models import Automation, AutomationExecution
from apps.channels.models import Channel
from apps.inbox.models import Attachment, Conversation, Customer, InternalNote, Message, Order, Tag
from apps.sales.models import Lead


class TagS(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["id", "name", "color"]


class AttachmentS(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = Attachment
        fields = ["id", "name", "size", "content_type", "url"]

    def get_url(self, o):
        return o.file.url


class MessageS(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()
    attachments = AttachmentS(many=True, read_only=True)

    class Meta:
        model = Message
        fields = ["id", "direction", "sender_type", "author_name", "body", "status", "error", "created_at", "attachments"]

    def get_author_name(self, o):
        return o.author.display_name if o.author else ("AI" if o.sender_type == "ai" else "")


class NoteS(serializers.ModelSerializer):
    author_name = serializers.CharField(source="author.display_name", read_only=True, default="")

    class Meta:
        model = InternalNote
        fields = ["id", "body", "author_name", "created_at"]


class CustomerS(serializers.ModelSerializer):
    tags = TagS(many=True, read_only=True)
    conversation_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Customer
        fields = ["id", "name", "email", "phone", "country", "type", "segment", "tags", "notes", "lifetime_value",
                  "last_interaction_at", "conversation_count", "is_demo", "created_at"]
        read_only_fields = ["segment", "lifetime_value", "last_interaction_at", "is_demo", "created_at"]


class OrderS(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = ["id", "customer", "number", "status", "total", "currency", "items", "tracking", "placed_at"]


class ConversationListS(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.display", read_only=True)
    channel_type = serializers.CharField(source="channel.type", read_only=True)
    assignee_name = serializers.CharField(source="assignee.display_name", read_only=True, default="")
    tags = TagS(many=True, read_only=True)

    class Meta:
        model = Conversation
        fields = ["id", "customer", "customer_name", "channel_type", "subject", "status", "priority", "assignee",
                  "assignee_name", "unread_count", "last_message_at", "last_message_preview", "last_direction",
                  "category", "sentiment", "intent", "ai_handled", "tags", "is_demo"]


class LeadS(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.display", read_only=True)
    assignee_name = serializers.CharField(source="assignee.display_name", read_only=True, default="")

    class Meta:
        model = Lead
        fields = ["id", "customer", "customer_name", "conversation", "title", "stage", "value", "currency", "source",
                  "assignee", "assignee_name", "follow_up_date", "probability", "position", "lost_reason", "created_at", "closed_at"]
        read_only_fields = ["closed_at", "created_at"]


class DocS(serializers.ModelSerializer):
    class Meta:
        model = KnowledgeDocument
        fields = ["id", "title", "kind", "status", "error", "chunk_count", "char_count", "is_demo", "created_at"]


class AutomationS(serializers.ModelSerializer):
    class Meta:
        model = Automation
        fields = ["id", "name", "trigger", "conditions", "actions", "enabled", "allow_external_send", "run_count", "created_at"]
        read_only_fields = ["run_count", "created_at"]


class ExecutionS(serializers.ModelSerializer):
    automation_name = serializers.CharField(source="automation.name", read_only=True)

    class Meta:
        model = AutomationExecution
        fields = ["id", "automation", "automation_name", "conversation", "status", "log", "created_at"]


class MemberS(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    name = serializers.CharField(source="user.display_name", read_only=True)
    open_conversations = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Membership
        fields = ["id", "email", "name", "role", "department", "is_active", "open_conversations"]


class InviteS(serializers.ModelSerializer):
    class Meta:
        model = Invitation
        fields = ["id", "email", "role", "token", "pending", "created_at"]
        read_only_fields = ["token", "pending", "created_at"]


class NotificationS(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ["id", "title", "body", "link", "created_at"]


class AuditS(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.display_name", read_only=True, default="system")

    class Meta:
        model = AuditLog
        fields = ["id", "actor_name", "action", "target", "detail", "ip", "created_at"]
