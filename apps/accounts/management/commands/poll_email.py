from django.core.management.base import BaseCommand
from apps.channels.connectors import EmailConnector
from apps.channels.models import Channel
from apps.inbox.services import ingest_inbound


class Command(BaseCommand):
    help = "Fetch unseen mail over IMAP for every connected email channel (run from cron)."

    def handle(self, *a, **kw):
        n = 0
        for ch in Channel.objects.filter(type="email", status="connected", is_demo=False):
            for m in EmailConnector(ch).poll():
                if ingest_inbound(ch, m["external_user"], m["text"][:4000], name=m.get("name", ""), email=m.get("email", ""), external_id=m.get("external_id", ""), subject=m.get("subject", "")):
                    n += 1
        self.stdout.write(f"ingested {n} message(s)")
