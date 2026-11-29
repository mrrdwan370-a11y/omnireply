# STATE (resume file)
## Done
- 8 Django apps (accounts, channels, inbox, ai, sales, automation, api, web), bilingual AR/EN with RTL, 23 passing tests.
- Unified inbox, AI suggestions/classification/sentiment/summary, KB + BM25 RAG ("I don't know" when ungrounded), CRM, Kanban, automations, RBAC, plans (request-only billing), audit log, webhooks (Meta HMAC, Telegram secret), web chat widget, demo mode (isolated demo org).
- Dockerfile, docker-compose (db, redis, web, worker, beat), .env.example, docs/ARCHITECTURE.md.
## Next
- DONE: repo pushed; live at https://omnireplyai.pythonanywhere.com (PA account omnireplyai). TODO: OpenRouter key into ~/omnireply/.env.pa (AI_API_KEY) on PA + reload; admin account; verify openrouter.ai reachable from PA.
## Decisions
- Polling instead of websockets. Offline rules engine is the fallback when no LLM key. No payment provider: billing is a request form.
- Hosted demo = SQLite + synchronous tasks; full stack = docker-compose.
## Not implemented
- OCR for scanned PDFs, websockets, real payments, voice channels, embeddings (BM25 used instead).
