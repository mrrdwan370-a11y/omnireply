from celery import shared_task


@shared_task
def analyze_conversation_task(conversation_id):
    from apps.inbox.models import Conversation
    from .services import analyze_conversation
    conv = Conversation.objects.select_related("organization__subscription", "customer").get(pk=conversation_id)
    return analyze_conversation(conv).pk
