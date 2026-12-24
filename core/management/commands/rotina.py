import logging
import time
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import Company, Presentation
from core.routines import generate

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    def handle(self, *args, **kwargs):
        marker = Path('/backups/.ultima-rotina')
        while True:
            today = timezone.localdate().isoformat()
            try:
                if not marker.exists() or marker.read_text() != today:
                    expired = Presentation.objects.filter(self_service=True, expires__lte=timezone.now())
                    Company.objects.filter(active=True, demo=True, pk__in=expired.values('company_id')).update(active=False)
                    for company in Company.objects.filter(active=True):
                        generate(company)
                    call_command('backup')
                    marker.write_text(today)
            except Exception:
                logger.exception('Falha na rotina diária.')
            time.sleep(60)
