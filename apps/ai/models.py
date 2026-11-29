from django.db import models


class AIAnalysis(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="analyses")
    conversation = models.ForeignKey("inbox.Conversation", on_delete=models.CASCADE, related_name="analyses")
    category = models.CharField(max_length=20, blank=True)
    sentiment = models.CharField(max_length=10, blank=True)
    intent = models.CharField(max_length=24, blank=True)
    summary = models.JSONField(default=dict, blank=True)   # problem, previous_actions, status, next_step
    suggestions = models.JSONField(default=list, blank=True)  # [{style, text, grounded, sources}]
    provider = models.CharField(max_length=60, blank=True)  # which engine produced this (shown in UI)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["conversation", "-created_at"])]


class KnowledgeDocument(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="kb_docs")
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, default="txt")  # pdf/docx/txt/faq/catalog
    file = models.FileField(upload_to="kb/%Y/%m/", blank=True)
    status = models.CharField(max_length=12, default="processing")  # processing/ready/failed
    error = models.CharField(max_length=300, blank=True)
    chunk_count = models.PositiveIntegerField(default=0)
    char_count = models.PositiveIntegerField(default=0)
    is_demo = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class KnowledgeChunk(models.Model):
    document = models.ForeignKey(KnowledgeDocument, on_delete=models.CASCADE, related_name="chunks")
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE)
    index = models.PositiveIntegerField()
    text = models.TextField()

    class Meta:
        ordering = ["document_id", "index"]
        indexes = [models.Index(fields=["organization"])]
