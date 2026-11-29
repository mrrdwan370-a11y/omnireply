from django import template
from django.utils.html import conditional_escape
from django.utils.safestring import mark_safe

from apps.channels.models import CHANNEL_TYPES
from apps.web.i18n import translate

register = template.Library()
ICONS = {"whatsapp": "bi-whatsapp", "messenger": "bi-messenger", "instagram": "bi-instagram", "telegram": "bi-telegram",
         "webchat": "bi-chat-dots-fill", "email": "bi-envelope-fill", "demo": "bi-play-circle"}


@register.simple_tag(takes_context=True)
def tr(context, text):
    return translate(text, context.get("lang", "en"))


@register.simple_tag(takes_context=True)
def trf(context, text, *args):
    return translate(text, context.get("lang", "en")).format(*args)


@register.filter
def ch_icon(t):
    return ICONS.get(t, "bi-chat")


@register.filter
def ch_label(t):
    return dict(CHANNEL_TYPES).get(t, t)


@register.filter
def initials(name):
    parts = (name or "?").split()
    return (parts[0][:1] + (parts[1][:1] if len(parts) > 1 else "")).upper()


@register.filter
def has_perm(perms, p):
    return p in (perms or [])


@register.filter
def get(d, k):
    try:
        return d.get(k)
    except Exception:
        return None


@register.filter
def tl(text, lang):
    return translate(text, lang)
