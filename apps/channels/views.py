import json
import logging
import re
import secrets

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from apps.common import rate_limited
from apps.inbox.models import Conversation, CustomerIdentity, Message
from apps.inbox.services import ingest_inbound

from .connectors import get_connector
from .models import Channel

log = logging.getLogger(__name__)


@csrf_exempt
def webhook(request, ctype, token):
    """Inbound webhook for whatsapp / messenger / instagram / telegram.
    Meta: GET = subscription verification (hub.verify_token), POST = X-Hub-Signature-256 verified.
    Telegram: X-Telegram-Bot-Api-Secret-Token verified. Unsigned/invalid requests are rejected."""
    if rate_limited(request, "webhook", 300):
        return HttpResponse(status=429)
    ch = Channel.objects.filter(webhook_token=token, type=ctype).select_related("organization").first()
    if not ch or ch.is_demo:
        return HttpResponse(status=404)
    conn = get_connector(ch)
    if request.method == "GET":
        if request.GET.get("hub.mode") == "subscribe" and secrets.compare_digest(request.GET.get("hub.verify_token", ""), ch.verify_token):
            return HttpResponse(request.GET.get("hub.challenge", ""))
        return HttpResponse(status=403)
    if request.method != "POST":
        return HttpResponse(status=405)
    if not conn.verify_webhook(request):
        log.warning("webhook signature rejected for channel %s", ch.pk)
        return HttpResponse(status=403)
    try:
        payload = json.loads(request.body or b"{}")
    except ValueError:
        return HttpResponse(status=400)
    n = 0
    for m in conn.parse_inbound(payload):
        if m.get("external_user") and m.get("text"):
            if ingest_inbound(ch, str(m["external_user"]), m["text"][:4000], name=m.get("name", ""), phone=m.get("phone", ""),
                              email=m.get("email", ""), external_id=m.get("external_id", "")):
                n += 1
    return JsonResponse({"received": n})


# ---------------- Website live chat widget (fully functional, no external credentials) ----------------
def _chan(token):
    return get_object_or_404(Channel, webhook_token=token, type="webchat")


def _cors(resp):
    resp["Access-Control-Allow-Origin"] = "*"
    resp["Access-Control-Allow-Headers"] = "Content-Type"
    return resp


WIDGET_JS = r"""(function(){
var T="__TOKEN__",B="__BASE__",C="__COLOR__",TITLE=__TITLE__;
var vid=localStorage.getItem("omni_vid_"+T);if(!vid){vid="v"+Math.random().toString(36).slice(2)+Date.now().toString(36);localStorage.setItem("omni_vid_"+T,vid)}
var last=0,open=false;
var s=document.createElement("style");s.textContent=".omw-b{position:fixed;bottom:20px;right:20px;width:56px;height:56px;border-radius:50%;background:"+C+";color:#fff;border:0;cursor:pointer;box-shadow:0 6px 24px rgba(0,0,0,.25);font-size:24px;z-index:99999}.omw-p{position:fixed;bottom:88px;right:20px;width:340px;max-width:calc(100vw - 24px);height:460px;background:#fff;border-radius:14px;box-shadow:0 12px 40px rgba(0,0,0,.28);display:none;flex-direction:column;overflow:hidden;font:14px system-ui,sans-serif;z-index:99999}.omw-h{background:"+C+";color:#fff;padding:14px 16px;font-weight:600}.omw-m{flex:1;overflow:auto;padding:12px;background:#f6f7fb}.omw-r{margin:6px 0;display:flex}.omw-r span{padding:8px 12px;border-radius:14px;max-width:80%;white-space:pre-wrap}.omw-in{justify-content:flex-start}.omw-in span{background:#fff;color:#222}.omw-out{justify-content:flex-end}.omw-out span{background:"+C+";color:#fff}.omw-f{display:flex;border-top:1px solid #e5e7eb}.omw-f input{flex:1;border:0;padding:12px;outline:0;font-size:14px}.omw-f button{border:0;background:none;color:"+C+";font-weight:600;padding:0 14px;cursor:pointer}";document.head.appendChild(s);
var b=document.createElement("button");b.className="omw-b";b.innerHTML="&#128172;";b.setAttribute("aria-label","Chat");
var p=document.createElement("div");p.className="omw-p";p.innerHTML='<div class="omw-h"></div><div class="omw-m"></div><form class="omw-f"><input placeholder="Type a message..." maxlength="1000"><button>Send</button></form>';
p.firstChild.textContent=TITLE;document.body.appendChild(b);document.body.appendChild(p);
var m=p.querySelector(".omw-m"),f=p.querySelector("form"),i=p.querySelector("input");
function add(c,t){var r=document.createElement("div");r.className="omw-r omw-"+c;var x=document.createElement("span");x.textContent=t;r.appendChild(x);m.appendChild(r);m.scrollTop=m.scrollHeight}
b.onclick=function(){open=!open;p.style.display=open?"flex":"none";if(open)poll()};
f.onsubmit=function(e){e.preventDefault();var t=i.value.trim();if(!t)return;i.value="";add("out",t);
fetch(B+"/webhooks/widget/"+T+"/send/",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({visitor:vid,text:t,name:localStorage.getItem("omni_name")||""})}).then(function(r){return r.json()}).then(function(d){if(d.id>last)last=d.id}).catch(function(){add("in","(message could not be sent)")})};
function poll(){if(!open)return;fetch(B+"/webhooks/widget/"+T+"/poll/?visitor="+vid+"&after="+last).then(function(r){return r.json()}).then(function(d){(d.messages||[]).forEach(function(x){last=Math.max(last,x.id);if(x.direction==="out")add("in",x.text)})}).catch(function(){});setTimeout(poll,3500)}
})();"""


def widget_js(request, token):
    ch = _chan(token)
    cfg = ch.config or {}
    color = re.sub(r"[^#0-9a-fA-F]", "", cfg.get("color", "#4f46e5"))[:9] or "#4f46e5"
    js = (WIDGET_JS.replace("__TOKEN__", ch.webhook_token).replace("__BASE__", settings.PUBLIC_BASE_URL)
          .replace("__COLOR__", color).replace("__TITLE__", json.dumps(cfg.get("title") or ch.organization.name)))
    return _cors(HttpResponse(js, content_type="application/javascript"))


@csrf_exempt
def widget_send(request, token):
    if request.method == "OPTIONS":
        return _cors(HttpResponse())
    ch = _chan(token)
    if request.method != "POST" or rate_limited(request, "widget", 40):
        return _cors(HttpResponse(status=429 if request.method == "POST" else 405))
    try:
        d = json.loads(request.body or b"{}")
    except ValueError:
        return _cors(HttpResponse(status=400))
    vid, text = str(d.get("visitor", ""))[:60], str(d.get("text", "")).strip()[:1000]
    if not re.fullmatch(r"[A-Za-z0-9]{6,60}", vid) or not text:
        return _cors(HttpResponse(status=400))
    msg = ingest_inbound(ch, vid, text, name=str(d.get("name", ""))[:80])
    return _cors(JsonResponse({"id": msg.id if msg else 0}))


def widget_poll(request, token):
    ch = _chan(token)
    vid = request.GET.get("visitor", "")
    ident = CustomerIdentity.objects.filter(organization=ch.organization, channel_type="webchat", external_id=vid).first()
    if not ident:
        return _cors(JsonResponse({"messages": []}))
    try:
        after = int(request.GET.get("after", 0))
    except ValueError:
        after = 0
    qs = Message.objects.filter(conversation__customer=ident.customer, conversation__channel=ch, id__gt=after,
                                direction="out").exclude(status="failed")[:30]
    return _cors(JsonResponse({"messages": [{"id": m.id, "direction": m.direction, "text": m.body} for m in qs]}))
