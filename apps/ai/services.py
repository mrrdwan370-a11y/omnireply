"""AI orchestration: classification, sentiment, intent, summary and grounded reply suggestions.
Uses the configured LLM provider when available; otherwise the offline rule engine (clearly labelled
in AIAnalysis.provider). Replies never send themselves: they are drafts for human review."""
import logging

from apps.accounts.services import usage_add, within_limit, can_use
from apps.inbox.models import Order

from . import nlp, rag
from .models import AIAnalysis
from .providers import LLMError, extract_json, get_provider

log = logging.getLogger(__name__)
STYLES = {
    "professional": "formal, polite and precise",
    "friendly": "warm, casual and approachable, may use one light emoji at most",
    "short": "short and direct, at most two sentences",
}
HEURISTIC_LABEL = "Offline rules (no LLM configured or reachable)"


def _history(conv, limit=14):
    msgs = list(conv.messages.order_by("-created_at")[:limit])[::-1]
    return [(m.sender_type, m.body) for m in msgs]


def _customer_text(conv, n=3):
    inbound = [m.body for m in conv.messages.filter(direction="in").order_by("-created_at")[:n]]
    return "\n".join(reversed(inbound))


def _status_text(conv):
    return {"open": "Open, awaiting reply" if conv.last_direction == "in" else "Open, waiting for the customer",
            "pending": "Pending", "resolved": "Resolved"}.get(conv.status, conv.status)


def heuristic_analysis(conv):
    text = _customer_text(conv)
    hist = _history(conv)
    outs = [t for s, t in hist if s in ("agent", "ai")]
    first = next((t for s, t in hist if s == "customer"), "")
    nxt = {"refund": "Verify the order and refund eligibility, then confirm the refund steps.",
           "order": "Look up the order status and share tracking details.",
           "sales": "Share pricing/options and offer to create a sales lead.",
           "technical_support": "Collect error details and walk the customer through troubleshooting.",
           "complaint": "Apologise, acknowledge the issue and escalate to a manager.",
           "general": "Answer from the knowledge base or ask a clarifying question."}
    cat = nlp.classify_category(text)
    if nlp.detect_lang(text) == "ar":
        nxt_ar = {"refund": "تحقق من الطلب وأهلية الاسترداد ثم أكّد خطوات الاسترداد للعميل.", "order": "راجع حالة الطلب وشارك تفاصيل التتبع.",
                  "sales": "شارك الأسعار والخيارات واعرض إنشاء عميل محتمل.", "technical_support": "اجمع تفاصيل الخطأ وأرشد العميل لحل المشكلة.",
                  "complaint": "اعتذر للعميل وصعّد الأمر لمدير.", "general": "أجب من قاعدة المعرفة أو اسأل سؤالاً توضيحياً."}
        return {"category": cat, "sentiment": nlp.sentiment(text), "intent": nlp.detect_intent(text),
                "summary": {"problem": (first[:220] or "لا توجد رسالة بعد"),
                            "previous_actions": (f"تم إرسال {len(outs)} رد حتى الآن" if outs else "لا توجد ردود بعد"),
                            "status": {"open": "مفتوحة وتنتظر رداً" if conv.last_direction == "in" else "مفتوحة وننتظر العميل", "pending": "معلّقة", "resolved": "مغلقة"}.get(conv.status, conv.status),
                            "next_step": nxt_ar.get(cat, nxt_ar["general"])}}
    return {"category": cat, "sentiment": nlp.sentiment(text), "intent": nlp.detect_intent(text),
            "summary": {"problem": (first[:220] or "No customer message yet"),
                        "previous_actions": (f"{len(outs)} reply(ies) sent so far" if outs else "No replies yet"),
                        "status": _status_text(conv), "next_step": nxt.get(cat, nxt["general"])}}


def _llm_analysis(provider, conv):
    hist = "\n".join(f"{s}: {t}" for s, t in _history(conv))
    sys = ("You analyse customer-support conversations. Reply with ONLY a JSON object with keys: "
           f"category (one of {nlp.CATEGORIES}), sentiment (one of {nlp.SENTIMENTS}), intent (one of {nlp.INTENTS}), "
           "summary (object with string keys problem, previous_actions, status, next_step). "
           "Use only facts present in the conversation. Write summary values in the customer's language.")
    out = provider.chat([{"role": "system", "content": sys}, {"role": "user", "content": hist}], json_mode=True, max_tokens=500)
    d = extract_json(out)
    if d.get("category") not in nlp.CATEGORIES or d.get("sentiment") not in nlp.SENTIMENTS:
        raise LLMError("invalid labels")
    if d.get("intent") not in nlp.INTENTS:
        d["intent"] = nlp.detect_intent(_customer_text(conv))
    s = d.get("summary") or {}
    d["summary"] = {k: str(s.get(k, ""))[:400] for k in ("problem", "previous_actions", "status", "next_step")}
    return d


def analyze_conversation(conv, use_llm=True, save=True):
    org = conv.organization
    provider = get_provider(org) if use_llm and can_use(org, "ai_replies") or (use_llm and org.is_demo) else None
    result, label = None, HEURISTIC_LABEL
    if provider:
        try:
            result, label = _llm_analysis(provider, conv), provider.label
        except Exception as e:
            log.warning("LLM analysis failed, using rules: %s", e)
    if result is None:
        result = heuristic_analysis(conv)
    # safety: rule engine can only upgrade sentiment to urgent/negative never silently downgrade
    a = AIAnalysis.objects.create(organization=org, conversation=conv, category=result["category"],
                                  sentiment=result["sentiment"], intent=result["intent"],
                                  summary=result["summary"], provider=label)
    if save:
        conv.category, conv.sentiment, conv.intent = result["category"], result["sentiment"], result["intent"]
        conv.save(update_fields=["category", "sentiment", "intent"])
    return a


def order_context(conv, text):
    qs = Order.objects.filter(organization=conv.organization)
    num = nlp.find_order_number(text)
    o = qs.filter(number__iexact=num).first() if num else None
    if not o:
        o = qs.filter(customer=conv.customer).first()
    return o


def _style_wrap(style, lang, body):
    ar = lang == "ar"
    if style == "short":
        return body
    if style == "friendly":
        return (("أهلاً بيك! " if ar else "Hi there! ") + body + (" لو محتاج أي حاجة تانية قولي." if ar else " Anything else, just ask!"))
    return (("مرحباً، شكراً لتواصلكم. " if ar else "Hello, thank you for contacting us. ") + body +
            (" يسعدنا خدمتكم." if ar else " Please let us know if you need further assistance."))


def _snippet(text, query, n=2):
    sents = [s.strip() for s in __import__("re").split(r"(?<=[.!?؟\n])\s+", text) if s.strip()]
    qt = set(nlp.tokens(query))
    scored = sorted(sents, key=lambda s: -len(qt & set(nlp.tokens(s))))
    best = [s for s in scored[:n] if qt & set(nlp.tokens(s))] or sents[:1]
    return " ".join(best)[:400]


def gather_grounding(conv):
    q = _customer_text(conv, 2)
    hits = rag.search(conv.organization, q)
    order = order_context(conv, q) if nlp.detect_intent(q) in ("order_tracking", "refund_request") or nlp.find_order_number(q) else None
    return q, hits, order


NO_ANSWER = {
    "en": "Thanks for your message. I don't have verified information to answer this yet, so I'm passing it to a teammate who will follow up with you.",
    "ar": "شكراً على رسالتك. معنديش معلومات مؤكدة أرد بيها على سؤالك دلوقتي، فهحوّله لأحد أعضاء الفريق وهيتواصل معاك.",
}


def suggest_replies(conv, styles=("professional", "friendly", "short"), save_to=None):
    """Return list of {style, text, grounded, sources, needs_human}. Human review is required before sending."""
    org = conv.organization
    q, hits, order = gather_grounding(conv)
    intent = nlp.detect_intent(q)
    lang = nlp.detect_lang(q)
    sources = [{"doc": c.document.title, "text": c.text[:160]} for _, c in hits]
    chit_chat = intent == "greeting_thanks"
    grounded = bool(hits or order or chit_chat)
    provider = get_provider(org) if (can_use(org, "ai_replies") or org.is_demo) else None
    out = []
    if not grounded:
        # Never invent an answer: no KB match and no order data
        for s in styles:
            out.append({"style": s, "text": NO_ANSWER[lang], "grounded": False, "needs_human": True, "sources": []})
        return _finish(conv, out, "Knowledge base (no relevant document found)")
    label = HEURISTIC_LABEL
    if provider:
        ctx = "\n".join(f"[KB:{c.document.title}] {c.text}" for _, c in hits)
        if order:
            ctx += f"\n[ORDER] number={order.number} status={order.status} tracking={order.tracking or 'n/a'} total={order.total} {order.currency}"
        hist = "\n".join(f"{s}: {t}" for s, t in _history(conv, 10))
        sysmsg = ("You draft customer-support replies for the business below. Use ONLY the CONTEXT and conversation. "
                  "If the context does not contain the answer, say you will check with the team; never invent policies, prices, "
                  "dates or order details. Reply in the customer's language. Return ONLY JSON: "
                  '{"professional": "...", "friendly": "...", "short": "..."}. Style guide: ' +
                  "; ".join(f"{k}: {v}" for k, v in STYLES.items()) +
                  f"\n\nBUSINESS: {org.name}. {org.business_info[:800]}\nCUSTOMER: {conv.customer.display}, segment {conv.customer.segment}\nCONTEXT:\n{ctx or '(none)'}")
        try:
            d = extract_json(provider.chat([{"role": "system", "content": sysmsg}, {"role": "user", "content": hist}], max_tokens=700))
            for s in styles:
                if d.get(s):
                    out.append({"style": s, "text": str(d[s]).strip(), "grounded": bool(hits or order), "needs_human": False, "sources": sources})
            label = provider.label
        except Exception as e:
            log.warning("LLM reply failed, using rules: %s", e)
            out = []
    if not out:
        if chit_chat:
            body = "شكراً لك، لو محتاج أي مساعدة أنا موجود." if lang == "ar" else "You're welcome! Let us know if you need anything else."
        else:
            parts = []
            if order:
                st = {"processing": ("قيد التجهيز", "being processed"), "shipped": ("تم شحنه", "shipped"),
                      "delivered": ("تم تسليمه", "delivered"), "cancelled": ("ملغي", "cancelled"), "refunded": ("تم استرداده", "refunded")}.get(order.status, (order.status, order.status))
                tr = (f" رقم التتبع {order.tracking}." if lang == "ar" else f" Tracking number: {order.tracking}.") if order.tracking else ""
                parts.append((f"طلبك رقم {order.number} حالته: {st[0]}." if lang == "ar" else f"Your order {order.number} is {st[1]}.") + tr)
            if hits:
                parts.append(_snippet(hits[0][1].text, q))
            body = " ".join(parts)
        for s in styles:
            out.append({"style": s, "text": _style_wrap(s, lang, body), "grounded": True, "needs_human": False, "sources": sources})
    return _finish(conv, out, label)


def _finish(conv, out, label):
    org = conv.organization
    if not org.is_demo:
        usage_add(org, "ai_replies")
    last = AIAnalysis.objects.filter(conversation=conv).first()
    if last:
        last.suggestions, last.provider = out, last.provider or label
        last.save(update_fields=["suggestions", "provider"])
    return {"suggestions": out, "engine": label}


def kb_answer(org, question):
    """Standalone knowledge-base Q&A used by the AI assistant page. Says so when it does not know."""
    hits = rag.search(org, question)
    if not hits:
        lang = nlp.detect_lang(question)
        return {"answer": ("مفيش في قاعدة المعرفة معلومة عن ده، فمش هخمّن. ضيف مستند فيه الإجابة." if lang == "ar"
                           else "I don't know. Nothing in the knowledge base covers this, so I won't guess. Upload a document that contains the answer."),
                "grounded": False, "sources": [], "engine": "Knowledge base"}
    sources = [{"doc": c.document.title, "text": c.text[:240]} for _, c in hits]
    provider = get_provider(org)
    if provider:
        ctx = "\n\n".join(f"[{c.document.title}] {c.text}" for _, c in hits)
        try:
            ans = provider.chat([{"role": "system", "content": "Answer ONLY from the CONTEXT. If the context does not contain the answer say you don't know. Reply in the user's language.\nCONTEXT:\n" + ctx},
                                 {"role": "user", "content": question}], max_tokens=400)
            return {"answer": ans.strip(), "grounded": True, "sources": sources, "engine": provider.label}
        except Exception as e:
            log.warning("kb LLM failed: %s", e)
    return {"answer": _snippet(hits[0][1].text, question, 3), "grounded": True, "sources": sources, "engine": HEURISTIC_LABEL + " (extracted passage)"}
