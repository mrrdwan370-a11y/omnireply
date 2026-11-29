from django.core.management.base import BaseCommand
from apps.automation.engine import run_unanswered_sweep


class Command(BaseCommand):
    help = "Run the unanswered-conversation automation sweep (cron / scheduled task)."

    def handle(self, *a, **kw):
        self.stdout.write(f"triggered {run_unanswered_sweep()} automation run(s)")
