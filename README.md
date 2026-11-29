# OmniReply AI
Multi-tenant omnichannel customer communication SaaS: unified inbox (WhatsApp, Messenger, Instagram, Telegram, email, web chat), AI reply suggestions, classification, sentiment, summaries, knowledge base with RAG, CRM, Kanban pipeline, automations, team roles, plans. Arabic and English UI with RTL.

## Two ways to run
- **Full stack** (Postgres, Redis, Celery): `cp .env.example .env && docker compose up --build`
- **Local/simple** (SQLite, sync tasks): `pip install -r requirements.txt && python manage.py migrate && python manage.py createcachetable && python manage.py runserver`
The hosted public demo runs the simple mode (`DEPLOYMENT_MODE=demo-hosted`); the UI banner says so.

## Honest status
- Real: auth, tenants, RBAC, inbox, KB/RAG, CRM, automations, webhooks with signature checks, web chat widget, audit log, API, tests.
- Channels show "not connected" until you enter real credentials. "Try demo" loads clearly labelled sample data that never sends.
- AI: with `AI_API_KEY` it uses an OpenAI-compatible LLM; otherwise an offline rules engine. Answers must come from the KB, else "I don't know".
- Billing: no payment provider connected; upgrades are requests only.
- Not implemented: OCR, websockets (polling used), embeddings (BM25), payments.

Create an admin: `python manage.py createsuperuser`. Tests: `python manage.py test tests`. Docs: docs/ARCHITECTURE.md, STATE.md, ROADMAP.md.
