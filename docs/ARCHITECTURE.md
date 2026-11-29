# Architecture
Django 5 + DRF. Multi-tenant by `organization` FK on every row; `TenantMiddleware` resolves membership; every API queryset filters by `request.org`.
## Schema (main tables)
- accounts: User, Organization, Membership(role owner/manager/support/sales), Invitation, Subscription, BillingRecord, UsageRecord, Notification, AuditLog
- channels: Channel(type, status, webhook_token, is_demo), ChannelCredential (Fernet-encrypted)
- inbox: Customer, Identity, Order, Conversation, Message, Attachment, Note, Tag, ConversationTag, ConversationAssignment
- ai: KnowledgeDocument, KnowledgeChunk, AI analysis fields on Conversation
- sales: Lead (Kanban stage). automation: Automation, AutomationRun
## API (/api/v1, token auth at /api/v1/auth/token/)
conversations (+poll, reply, assign, status, priority, labels, note, analyze, suggest), customers, orders, leads, knowledge (+upload, ask), automations, channels, team, notifications, analytics, usage, audit-logs.
Webhooks: /webhooks/<channel>/<token>/ ; web chat widget: /webhooks/widget/<token>.js, /send/, /poll/.
## AI
Provider abstraction (OpenAI-compatible, Ollama, offline rules engine). Replies come only from retrieved KB text; otherwise "no verified info, passing to a teammate".
## Deployment
Full: docker-compose (Postgres, Redis, Celery). Hosted demo: SQLite, tasks run synchronously (`DEPLOYMENT_MODE=demo-hosted`).
