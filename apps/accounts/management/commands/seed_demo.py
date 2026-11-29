from django.core.management.base import BaseCommand
from apps.accounts.models import User
from apps.accounts.services import create_organization
from apps.web import demo


class Command(BaseCommand):
    help = "Create a labelled demo workspace: manage.py seed_demo owner@example.com password"

    def add_arguments(self, p):
        p.add_argument("email"); p.add_argument("password")

    def handle(self, email, password, **kw):
        u = User.objects.create_user(email, password, first_name="Demo Owner")
        org = create_organization(u, "Nile Gadgets (demo)", "E-commerce", demo=True)
        org.onboarded, org.business_info = True, demo.BUSINESS_INFO
        org.save()
        demo.load(org, u)
        self.stdout.write(f"Demo workspace ready for {email}")
