import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Company, User
from core.scenario import seed


class Command(BaseCommand):
    help = 'Prepara a empresa fictícia e o acesso local de apresentação.'

    @transaction.atomic
    def handle(self, *args, **kwargs):
        email = os.environ.get('PRESENTER_EMAIL')
        password = os.environ.get('PRESENTER_PASSWORD')
        if not email or not password:
            raise CommandError('As credenciais do apresentador são necessárias.')
        host = User.objects.filter(email__iexact=email).first()
        if host is None:
            company = Company.objects.create(name='Vértice Elevadores', demo=True)
            User.objects.create_user(username=email, email=email, password=password,
                                     first_name='Rafael',last_name='Mendes',role='owner',host=True,company=company)
            seed(company)
