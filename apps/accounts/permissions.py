from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.http import JsonResponse
from django.shortcuts import redirect
from rest_framework.permissions import BasePermission


def has_perm(request, perm):
    m = request.membership
    return bool(m) and (perm in m.perms)


def require_perm(perm):
    """View decorator for HTML views."""
    def deco(fn):
        @wraps(fn)
        def wrapper(request, *a, **kw):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not request.membership:
                return redirect("onboarding")
            if perm and not has_perm(request, perm):
                from django.shortcuts import render
                return render(request, "web/forbidden.html", status=403)
            return fn(request, *a, **kw)
        return wrapper
    return deco


class OrgPermission(BasePermission):
    """DRF: authenticated, belongs to an org, and has the view's required perm."""
    def has_permission(self, request, view):
        if not request.user.is_authenticated or not request.membership:
            return False
        perm = getattr(view, "required_perm", None)
        return perm is None or perm in request.membership.perms
