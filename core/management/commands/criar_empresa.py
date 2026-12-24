from getpass import getpass

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction

from core.models import Company, User
from core.scenario import seed


class Command(BaseCommand):
    help = 'Cadastra uma empresa independente e seu gestor local.'

    def add_arguments(self, parser):
        parser.add_argument('--nome', required=True)
        parser.add_argument('--email', required=True)
        parser.add_argument('--demo', action='store_true')

    def handle(self, *args, **options):
        name = options['nome'].strip()
        email = options['email'].strip().lower()
        try:
            validate_email(email)
        except ValidationError as exc:
            raise CommandError('Informe um endereço de e-mail válido.') from exc
        if not name or len(name) > 100 or len(email) > 150:
            raise CommandError('Confira o tamanho do nome e do e-mail.')
        if User.objects.filter(email__iexact=email).exists():
            raise CommandError('Já existe uma conta para esse e-mail.')
        demo = options['demo']
        password = getpass('Senha do novo gestor: ')
        if password != getpass('Confirme a senha: '):
            raise CommandError('As senhas não conferem.')
        user = User(username=email, email=email, role='owner', host=demo)
        try:
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError(' '.join(exc.messages)) from exc
        with transaction.atomic():
            company = Company.objects.create(name=name, demo=demo)
            user.company = company
            user.set_password(password)
            user.save()
            if demo:
                seed(company)
        self.stdout.write(self.style.SUCCESS(f'Empresa #{company.pk} criada.'))
