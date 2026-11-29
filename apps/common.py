"""Run a task via Celery when a broker is configured (full-stack mode), else synchronously."""
from django.conf import settings


def run_task(task, *args):
    if settings.CELERY_ENABLED:
        return task.delay(*args)
    return task.apply(args=args).get()


def rate_limited(request, key, limit, window=60):
    """Simple fixed-window limiter on Django's cache. Returns True when the caller must be blocked."""
    from django.core.cache import cache
    ip = (request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR", "?"))
    k = f"rl:{key}:{ip}"
    try:
        n = cache.get(k, 0) + 1
        cache.set(k, n, window)
    except Exception:
        return False
    return n > limit
