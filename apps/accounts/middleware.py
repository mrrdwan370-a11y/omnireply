from django.utils.functional import SimpleLazyObject


def _resolve(request):
    from .models import Membership
    user = request.user
    if not user.is_authenticated:
        return None
    qs = Membership.objects.filter(user=user, is_active=True).select_related("organization__subscription")
    mid = request.session.get("membership_id")
    m = qs.filter(pk=mid).first() if mid else None
    if not m:
        m = qs.order_by("id").first()
        if m:
            request.session["membership_id"] = m.pk
    return m


class TenantMiddleware:
    """Attaches request.membership / request.org. Every tenant query is scoped by request.org."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.membership = SimpleLazyObject(lambda: _resolve(request))
        request.org = SimpleLazyObject(lambda: request.membership.organization if request.membership else None)
        return self.get_response(request)
