from celery import shared_task


@shared_task
def unanswered_sweep():
    from .engine import run_unanswered_sweep
    return run_unanswered_sweep()
