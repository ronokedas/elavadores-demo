from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Alert, Company, Contract, Lift, Preventive, Quote


@transaction.atomic
def generate(company, today=None):
    Company.objects.select_for_update().get(pk=company.pk)
    today = today or timezone.localdate()
    month = today.replace(day=1)
    contracts = Contract.objects.filter(company=company, building__active=True, active=True, status='active', end__gte=today)
    for contract in contracts:
        interval = max(contract.interval, 1)
        distance = (today.year - contract.start.year) * 12 + today.month - contract.start.month
        if contract.start <= today and distance % interval == 0:
            for lift in Lift.objects.filter(company=company, active=True, building=contract.building):
                Preventive.objects.get_or_create(company=company, lift=lift, month=month,
                    defaults={'contract': contract, 'scheduled': max(month, contract.start)})
        for kind, event in [('contract', contract.end), ('adjustment', contract.next_adjustment)]:
            remaining = (event - today).days
            for days in company.alert_days:
                if 0 <= remaining <= days:
                    Alert.objects.get_or_create(company=company, kind=kind, contract=contract,
                                                event_date=event, days=days)
    overdue = Preventive.objects.filter(company=company, active=True, month__lt=month, status__in=['scheduled','route','late'])
    for visit in overdue:
        if visit.status != 'late':
            visit.status = 'late'
            visit.save(update_fields=['status'])
        Alert.objects.get_or_create(company=company, kind='late', preventive=visit, event_date=visit.scheduled, days=0)
    quotes = Quote.objects.filter(company=company, active=True, status='sent')
    quotes.filter(valid_until__lt=today).update(status='expired')
    for quote in quotes.filter(valid_until__range=(today, today + timedelta(days=7))):
        Alert.objects.get_or_create(company=company, kind='quote', quote=quote, event_date=quote.valid_until, days=7)
