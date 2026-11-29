"""Offline rule-based NLP (English + Arabic). Used as the labelled fallback when no LLM is
configured/reachable, and as a validator for LLM output. This is keyword logic, not a trained model."""
import re

CATEGORIES = ["sales", "technical_support", "complaint", "order", "refund", "general"]
SENTIMENTS = ["positive", "neutral", "negative", "urgent"]
INTENTS = ["purchase_inquiry", "product_information", "order_tracking", "refund_request",
           "technical_assistance", "general_question", "greeting_thanks"]

_AR_DIAC = re.compile(r"[\u064B-\u065F\u0670\u0640]")


def normalize(text: str) -> str:
    t = (text or "").lower()
    t = _AR_DIAC.sub("", t)
    t = t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")
    return t


STOP = set("""a an the and or of to in on for with is are was were be it this that i you we my your our me at by from as
do does did can could would should will have has had not no yes please hi hello hey thanks thank if so but what when where how
which who about any there their they them than then also just""".split()) | set(normalize(w) for w in """في من على الى عن مع هل ما ما هو هي هذا هذه
انا انت نحن لي لك ان او و ثم كان يكون لا نعم من فضلك شكرا مرحبا السلام عليكم كيف متى اين ايه ده دي""".split())


def _stem(w):
    if re.match(r"[\u0621-\u064A]", w):
        for pre in ("ال", "بال", "وال", "لل", "ب", "و", "ل"):
            if w.startswith(pre) and len(w) - len(pre) >= 3:
                return w[len(pre):]
    return w


def tokens(text):
    ws = re.findall(r"[0-9a-zA-Z_\u0621-\u064A]+", normalize(text))
    return [_stem(w) for w in ws if w not in STOP and len(w) > 1]


def _has(text, words):
    t = normalize(text)
    return sum(1 for w in words if normalize(w) in t)


KW = {
    "refund": ["refund", "money back", "return my", "return the", "cancel my order", "charged twice", "استرجاع", "استرداد", "ارجاع", "فلوسي", "رجع فلوس", "الغاء الطلب"],
    "order": ["order", "tracking", "track", "shipping", "shipment", "delivery", "delivered", "where is my", "package", "طلب", "شحنه", "شحن", "توصيل", "تتبع", "وصل", "اوردر"],
    "technical_support": ["not working", "error", "bug", "crash", "can't login", "cannot login", "login", "password", "broken", "issue with the app", "doesn't work", "reset", "مشكله", "لا يعمل", "مش شغال", "خطا", "تسجيل الدخول", "كلمه المرور", "عطل"],
    "complaint": ["complaint", "unacceptable", "terrible", "worst", "disappointed", "angry", "rude", "scam", "never again", "bad service", "شكوي", "شكوى", "سيء", "سيئ", "زباله", "غير مقبول", "وحش", "اسوا", "نصب"],
    "sales": ["price", "pricing", "how much", "buy", "purchase", "quote", "discount", "plan", "demo", "interested", "subscribe", "offer", "bulk", "سعر", "اسعار", "كم", "اشتري", "شراء", "خصم", "عرض", "مهتم", "باقه", "اشتراك", "بكام", "عايز اشتري"],
}
URGENT = ["urgent", "asap", "immediately", "right now", "emergency", "today!", "عاجل", "ضروري", "حالا", "فورا", "دلوقتي"]
NEG = ["bad", "terrible", "worst", "angry", "disappointed", "unacceptable", "late", "still waiting", "not happy", "refund", "scam", "broken", "never", "useless", "rude", "سيء", "سيئ", "غاضب", "متاخر", "مش راضي", "زباله", "وحش", "نصب", "للاسف", "مستاء"]
POS = ["thanks", "thank you", "great", "love", "perfect", "awesome", "excellent", "amazing", "happy", "appreciate", "good", "شكرا", "ممتاز", "رائع", "حلو", "جميل", "تسلم", "احسنتم", "سعيد"]

INTENT_RULES = [
    ("refund_request", ["refund", "money back", "return", "استرجاع", "استرداد", "ارجاع", "فلوسي"]),
    ("order_tracking", ["where is my order", "tracking", "track", "shipping status", "delivery", "shipment", "تتبع", "فين الطلب", "شحنه", "وصل", "فين طلبي", "طلبي"]),
    ("purchase_inquiry", ["price", "how much", "buy", "purchase", "quote", "discount", "subscribe", "سعر", "اسعار", "بكام", "اشتري", "شراء", "خصم", "اشتراك"]),
    ("technical_assistance", ["not working", "error", "bug", "login", "password", "crash", "reset", "مشكله", "مش شغال", "لا يعمل", "تسجيل الدخول", "كلمه المرور"]),
    ("product_information", ["do you have", "features", "available", "size", "color", "specs", "include", "support", "ingredients", "هل يوجد", "متوفر", "مواصفات", "مميزات", "مقاس", "لون", "هل عندكم"]),
]


def classify_category(text):
    scores = {k: _has(text, v) for k, v in KW.items()}
    best = max(scores, key=lambda k: scores[k])
    if scores[best] == 0:
        return "general"
    # refund beats order when both match
    if scores["refund"] and scores["refund"] >= scores["order"]:
        return "refund"
    if scores["complaint"] >= 2 and scores["complaint"] > scores[best] - 1:
        return "complaint"
    return best


def detect_intent(text):
    for intent, words in INTENT_RULES:
        if _has(text, words):
            return intent
    if len(tokens(text)) <= 2 and _has(text, ["hi", "hello", "thanks", "thank", "مرحبا", "شكرا", "السلام"]):
        return "greeting_thanks"
    return "general_question"


def sentiment(text):
    if _has(text, URGENT):
        return "urgent"
    n, p = _has(text, NEG), _has(text, POS)
    if n > p:
        return "negative"
    if p > n:
        return "positive"
    return "neutral"


def detect_lang(text):
    ar = len(re.findall(r"[\u0600-\u06FF]", text or ""))
    return "ar" if ar > max(3, len(text or "") * 0.25) else "en"


ORDER_RE = re.compile(r"(?:#|order\s*(?:no\.?|number)?\s*[:#]?\s*)([A-Z]{0,4}-?\d{3,10})", re.I)


def find_order_number(text):
    m = ORDER_RE.search(text or "")
    return m.group(1).upper() if m else ""
