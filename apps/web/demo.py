"""Clearly-labelled demo workspace data: realistic bilingual sample conversations. Everything created
here is flagged is_demo=True (or lives in a demo org) and is shown with a Demo badge in the UI."""
import random
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from apps.accounts.models import Membership, Organization, User
from apps.ai import rag
from apps.ai.models import KnowledgeDocument
from apps.ai.services import analyze_conversation
from apps.automation.engine import seed_default_automations
from apps.channels.models import Channel
from apps.inbox.models import Conversation, ConversationTag, Customer, CustomerIdentity, InternalNote, Message, Order, Tag
from apps.sales.models import DEFAULT_PROB, Lead

BUSINESS_INFO = ("Nile Gadgets is a (fictional) online electronics store in Cairo selling phones, headphones, smart watches and accessories. "
                 "Support hours: 9am to 9pm Cairo time, Saturday to Thursday.")

KB_EN = """Return policy
You can return any unused product within 14 days of delivery for a full refund. The item must be in its original packaging. Refunds are issued to the original payment method within 5 to 7 business days after we receive the item.

Shipping
Standard shipping inside Egypt takes 2 to 4 business days and costs 60 EGP. Orders above 1500 EGP ship free. Express shipping in Cairo and Giza takes 24 hours and costs 120 EGP.

Warranty
All electronics include a 12 month warranty against manufacturing defects. Water damage and physical damage are not covered. To claim a warranty, contact support with your order number.

Payment methods
We accept cash on delivery, credit cards and Fawry. We do not offer installment plans at the moment.
"""
KB_AR = """سياسة الاسترجاع
يمكنك استرجاع أي منتج غير مستخدم خلال 14 يوماً من الاستلام واسترداد المبلغ كاملاً بشرط أن يكون في عبوته الأصلية. يتم رد المبلغ بنفس وسيلة الدفع خلال 5 إلى 7 أيام عمل من استلامنا المنتج.

الشحن
الشحن العادي داخل مصر من 2 إلى 4 أيام عمل بتكلفة 60 جنيه، والطلبات فوق 1500 جنيه شحنها مجاني. الشحن السريع في القاهرة والجيزة خلال 24 ساعة بتكلفة 120 جنيه.

الضمان
جميع الأجهزة الإلكترونية عليها ضمان 12 شهراً ضد عيوب الصناعة ولا يشمل الضمان أضرار المياه أو الكسر.
"""

H = 3600
# (channel, name, email/phone, country, lang, [(dir, sender, text, minutes_after_start)], start_hours_ago, status, priority, assignee_index, csat, tags)
CONVS = [
    ("whatsapp", "Mariam Hassan", "+201005550142", "Egypt", [("in", "customer", "السلام عليكم، أنا طلبت سماعة بلوتوث من يومين ورقم الطلب NG-10482 ولسه ماوصلتش. ممكن أعرف الشحنة فين؟", 0)], 0.4, "open", "normal", 0, None, ["order"]),
    ("messenger", "Karim Adel", "karim.adel@example.com", "Egypt", [("in", "customer", "Hi, how much is the Series 7 smart watch and do you have it in black? Planning to buy two for my team.", 0), ("out", "agent", "Hi Karim! The Series 7 is 4,200 EGP and yes, black is in stock. For two units we can discuss a bundle price.", 9), ("in", "customer", "Great, send me a quote for 2 with express shipping to Giza please.", 31)], 5, "open", "high", 1, None, ["sales", "quote"]),
    ("instagram", "Sara Mostafa", "sara.mostafa@example.com", "Egypt", [("in", "customer", "This is unacceptable. My earbuds stopped working after 3 weeks and nobody answers my emails. I want a refund NOW, this is the worst service.", 0)], 1.2, "open", "urgent", None, None, ["complaint", "refund"]),
    ("telegram", "Omar Fathy", "+201225550177", "Egypt", [("in", "customer", "مرحبا، هل الشاحن السريع 65 وات متوفر؟ وكم سعره؟", 0), ("out", "agent", "أهلاً أستاذ عمر، الشاحن 65 وات متوفر وسعره 750 جنيه.", 14), ("in", "customer", "تمام شكراً، هطلبه النهاردة", 22)], 7, "resolved", "normal", 1, 5, ["sales"]),
    ("email", "Nadine Farouk", "nadine.f@example.com", "UAE", [("in", "customer", "Hello, I can't login to my account, the password reset email never arrives. Order #NG-10377 is also pending. Could you help?", 0), ("out", "agent", "Hi Nadine, sorry about that. I've triggered a manual reset, please check spam and let me know.", 42)], 26, "pending", "normal", 0, None, ["account"]),
    ("webchat", "Visitor 4821", "", "Egypt", [("in", "customer", "What is your return policy?", 0)], 0.1, "open", "normal", None, None, []),
    ("whatsapp", "Youssef Ibrahim", "+201115550163", "Egypt", [("in", "customer", "عايز أرجع الساعة اللي اشتريتها، مش عاجباني، وعايز فلوسي. الاوردر #NG-10311", 0), ("out", "agent", "أهلاً يوسف، تقدر ترجعها خلال 14 يوم من الاستلام. هبعتلك الخطوات.", 18), ("in", "customer", "تمام ابعتها", 25)], 30, "open", "normal", 0, None, ["refund"]),
    ("messenger", "Laila Mahmoud", "laila.m@example.com", "Egypt", [("in", "customer", "Thank you so much! The headphones arrived today and the sound is amazing. Great service!", 0), ("out", "agent", "So happy to hear that, Laila! Enjoy them.", 12)], 50, "resolved", "low", 1, 5, ["happy"]),
    ("instagram", "Hana Tarek", "hana.t@example.com", "Egypt", [("in", "customer", "Hi! Do you ship to Alexandria and how long does it take?", 0), ("out", "agent", "Hi Hana, yes! Standard shipping takes 2-4 business days (60 EGP, free above 1500 EGP).", 25)], 72, "resolved", "normal", 0, 4, ["shipping"]),
    ("email", "Tamer Samir", "tamer.samir@example.com", "Egypt", [("in", "customer", "URGENT: my laptop charger exploded a spark and the cable melted. I need help immediately, this is dangerous.", 0), ("out", "agent", "Tamer, please stop using it and unplug it. We're sending a replacement and a prepaid return label today.", 6)], 100, "resolved", "urgent", 1, 3, ["safety"]),
    ("whatsapp", "Reem Khaled", "+201555550120", "Egypt", [("in", "customer", "أنا مهتمة بعرض الجملة للسماعات، عندي محل وعايزة 40 قطعة. في خصم كمية؟", 0)], 3, "open", "high", 1, None, ["sales", "wholesale"]),
    ("telegram", "Mostafa Nabil", "+201005550188", "Egypt", [("in", "customer", "Does the warranty cover water damage on the smart watch?", 0)], 2.5, "open", "normal", None, None, ["warranty"]),
    ("webchat", "Visitor 3107", "", "Egypt", [("in", "customer", "Do you offer installment plans?", 0)], 150, "resolved", "low", None, None, []),
    ("whatsapp", "Dina Ashraf", "+201225550111", "Egypt", [("in", "customer", "Where is my package? Tracking number never updates. Order NG-10455.", 0), ("out", "agent", "Hi Dina, checking with the courier now.", 20), ("in", "customer", "It's been 6 days, still waiting. Very late!", 600)], 200, "open", "high", 0, None, ["order", "delayed"]),
]
LEADS = [("Karim Adel", "Smart watch bundle x2", "negotiation", 8400), ("Reem Khaled", "Wholesale headphones x40", "interested", 22000), ("Omar Fathy", "65W charger", "won", 750),
         ("Mostafa Nabil", "Smart watch inquiry", "new", 4200), ("Hana Tarek", "Accessories starter pack", "contacted", 1800), ("Tamer Samir", "Charger replacement upsell", "lost", 1200),
         ("Laila Mahmoud", "Second headphones", "won", 2600)]
ORDERS = {"Mariam Hassan": [("NG-10482", "shipped", 1350, "EG-TRK-88213")], "Nadine Farouk": [("NG-10377", "processing", 980, "")],
          "Youssef Ibrahim": [("NG-10311", "delivered", 4200, "EG-TRK-77120")], "Laila Mahmoud": [("NG-10290", "delivered", 2600, "EG-TRK-66401"), ("NG-9988", "delivered", 1500, "EG-TRK-55012")],
          "Dina Ashraf": [("NG-10455", "shipped", 3150, "EG-TRK-90012")], "Sara Mostafa": [("NG-10199", "delivered", 890, "EG-TRK-60001")], "Omar Fathy": [("NG-10005", "delivered", 750, "EG-TRK-5001")]}


def _team(org):
    users = []
    for nm, em, role, dept in [("Nour Elsayed", "nour@demo.omnireply.invalid", "support", "Support"), ("Ahmed Gamal", "ahmed@demo.omnireply.invalid", "sales", "Sales")]:
        u = User.objects.filter(email=f"{org.pk}-{em}").first() or User.objects.create_user(f"{org.pk}-{em}", None, first_name=nm)
        u.set_unusable_password()
        u.save()
        Membership.objects.get_or_create(user=u, organization=org, defaults={"role": role, "department": dept})
        users.append(u)
    return users


def load(org, owner, mark_demo=True):
    now = timezone.now()
    agents = _team(org) if org.is_demo else []
    pool = [owner] + agents if agents else [owner]
    rng = random.Random(org.pk)
    chans = {}
    for t, nm in [("whatsapp", "WhatsApp (demo)"), ("messenger", "Messenger (demo)"), ("instagram", "Instagram (demo)"), ("telegram", "Telegram (demo)"), ("email", "Email (demo)")]:
        chans[t], _ = Channel.objects.get_or_create(organization=org, type=t, is_demo=True, defaults={"name": nm, "status": "demo"})
    web = Channel.objects.filter(organization=org, type="webchat").first()
    if not web:
        web = Channel.objects.create(organization=org, type="webchat", name="Website chat", status="connected", is_demo=False)
    chans["webchat"] = web
    tags = {}
    for conv_spec in CONVS:
        for tg in conv_spec[10]:
            tags[tg], _ = Tag.objects.get_or_create(organization=org, name=tg, defaults={"color": rng.choice(["#6366f1", "#0ea5e9", "#16a34a", "#f59e0b", "#e11d48", "#9333ea"])})
    custs = {}
    for ctype, name, contact, country, msgs, hrs, status, prio, ai_i, csat, tgs in CONVS:
        key = (name, contact)
        email = contact if "@" in contact else ""
        phone = contact if contact.startswith("+") else ""
        cust = Customer.objects.create(organization=org, name=name, email=email, phone=phone, country=country, is_demo=True,
                                       type="individual", last_interaction_at=now - timedelta(hours=hrs))
        CustomerIdentity.objects.get_or_create(customer=cust, organization=org, channel_type=ctype, external_id=(contact or f"demo-{cust.pk}"))
        custs[name] = cust
        start = now - timedelta(hours=hrs)
        conv = Conversation.objects.create(organization=org, customer=cust, channel=chans[ctype], subject=msgs[0][2][:70], status=status, priority=prio,
                                           is_demo=True, created_at=start, last_message_at=start,
                                           assignee=pool[ai_i % len(pool)] if ai_i is not None else None)
        first_in, last = None, None
        for direction, sender, text, mins in msgs:
            ts = start + timedelta(minutes=mins)
            m = Message.objects.create(conversation=conv, organization=org, direction=direction, sender_type=sender, body=text, created_at=ts,
                                       status="received" if direction == "in" else "local",
                                       author=conv.assignee if direction == "out" else None)
            last = (m, ts)
            if direction == "in" and not first_in:
                first_in = ts
            if direction == "out" and not conv.first_response_at:
                conv.first_response_at, conv.first_response_seconds = ts, int((ts - first_in).total_seconds())
        m, ts = last
        conv.last_message_at, conv.last_message_preview, conv.last_direction = ts, m.body[:150], m.direction
        conv.unread_count = 1 if (m.direction == "in" and status == "open") else 0
        if status == "resolved":
            conv.resolved_at, conv.satisfaction = ts + timedelta(minutes=10), csat
        conv.save()
        for tg in tgs:
            ConversationTag.objects.get_or_create(conversation=conv, tag=tags[tg])
        if prio == "urgent" and conv.assignee:
            InternalNote.objects.create(conversation=conv, author=conv.assignee, body="Customer is upset. Check warranty status before replying." if conv.sentiment != "x" else "")
        analyze_conversation(conv, use_llm=False)
    for name, orders in ORDERS.items():
        for num, st, total, trk in orders:
            Order.objects.get_or_create(organization=org, number=num, defaults={"customer": custs[name], "status": st, "total": Decimal(total), "currency": "EGP", "tracking": trk,
                                                                                   "items": [{"name": "Item", "qty": 1}], "placed_at": now - timedelta(days=rng.randint(3, 40))})
    for name, title, stage, value in LEADS:
        Lead.objects.create(organization=org, customer=custs[name], title=title, stage=stage, value=value, currency="EGP", source="chat", probability=DEFAULT_PROB[stage],
                            assignee=pool[-1], follow_up_date=(now + timedelta(days=rng.randint(1, 6))).date() if stage not in ("won", "lost") else None, is_demo=True)
    for c in custs.values():
        c.recompute()
    # older resolved conversations for the charts (messages spread over the last 2 weeks)
    for d in range(2, 14):
        for _ in range(rng.randint(2, 6)):
            ctype = rng.choice(["whatsapp", "messenger", "instagram", "telegram", "email", "webchat"])
            cust = rng.choice(list(custs.values()))
            ts = now - timedelta(days=d, hours=rng.randint(0, 10))
            conv = Conversation.objects.create(organization=org, customer=cust, channel=chans[ctype], subject="Earlier conversation", status="resolved", is_demo=True,
                                               created_at=ts, last_message_at=ts + timedelta(minutes=30), resolved_at=ts + timedelta(hours=1),
                                               assignee=rng.choice(pool), first_response_at=ts + timedelta(minutes=rng.randint(3, 40)),
                                               satisfaction=rng.choice([3, 4, 4, 5, 5, 5]), ai_handled=rng.random() < .3,
                                               sentiment=rng.choice(["positive", "positive", "neutral", "neutral", "negative"]),
                                               category=rng.choice(["sales", "order", "technical_support", "general", "refund"]), last_message_preview="(sample history)", last_direction="out")
            conv.first_response_seconds = int((conv.first_response_at - ts).total_seconds())
            conv.save()
            Message.objects.create(conversation=conv, organization=org, direction="in", sender_type="customer", body="(sample message)", created_at=ts)
            Message.objects.create(conversation=conv, organization=org, direction="out", sender_type="agent", body="(sample reply)", created_at=conv.first_response_at, status="local")
    for title, text in [("Nile Gadgets policies (EN, demo)", KB_EN), ("سياسات نايل جادجتس (AR, demo)", KB_AR)]:
        doc = KnowledgeDocument.objects.create(organization=org, title=title, kind="faq", is_demo=True)
        rag.ingest(doc, text)
    seed_default_automations(org, owner)


def remove(org):
    Conversation.objects.filter(organization=org, is_demo=True).delete()
    Customer.objects.filter(organization=org, is_demo=True).delete()
    from apps.sales.models import Lead as L
    L.objects.filter(organization=org, is_demo=True).delete()
    KnowledgeDocument.objects.filter(organization=org, is_demo=True).delete()
    Channel.objects.filter(organization=org, is_demo=True).delete()
    Order.objects.filter(organization=org, customer__isnull=True).delete()


def purge_old_demos(hours=24, keep=40):
    cutoff = timezone.now() - timedelta(hours=hours)
    qs = Organization.objects.filter(is_demo=True, created_at__lt=cutoff)
    for org in qs[:20]:
        for m in org.memberships.select_related("user"):
            u = m.user
            org_ids = u.memberships.count()
            if u.email.endswith("@demo.omnireply.invalid"):
                u.delete()
        org.delete()
