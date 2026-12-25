from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from .models import Alert, Building, Charge, ClientLink, Contract, Document, Issue, Lift, MessageLog, Order, Photo, Preventive, Quote, Ticket, User


def clear(company):
    if not company.demo:
        raise ValueError('Só é permitido limpar ambientes fictícios.')
    for model in (MessageLog, Charge, ClientLink, Alert, Document, Photo, Quote, Issue, Order, Preventive, Ticket, Contract, Lift, Building):
        model.objects.filter(company=company, active=True).update(active=False)


def seed(company):
    if not company.demo:
        raise ValueError('O cenário exige uma empresa fictícia.')
    today = timezone.localdate()
    month = today.replace(day=1)
    previous = (month-timedelta(days=1)).replace(day=1)
    visitors = {}
    for role, name in [('owner','Rafael Mendes'),('office','Ana Costa'),('tech','Lucas Nunes')]:
        user, _ = User.objects.get_or_create(username=f'demo-{company.pk}-{role}', defaults={
            'company':company, 'role':role, 'guest':True, 'first_name':name.split()[0],
            'last_name':name.split()[1], 'password':'!'})
        visitors[role] = user
    if Building.objects.filter(company=company, active=True).exists():
        return
    buildings = ['Residencial Guajará','Edifício Nazaré','Torre das Mangueiras','Residencial Batista Campos','Edifício Ver-o-Peso']
    lifts = []
    for i, name in enumerate(buildings):
        building=Building.objects.create(company=company,name=name,address=f'Rua de demonstração, {100+i*15}',
                                          district=['Umarizal','Nazaré','Marco','Batista Campos','Campina'][i],
                                          manager=['Maria Síndica','João Síndico','Ana Síndica','Carlos Síndico','Lúcia Síndica'][i],
                                          manager_phone=f'91 90000-000{i+1}', caretaker='Zelador fictício')
        contract=Contract.objects.create(company=company,building=building,start=today-timedelta(days=320),
                    end=today+timedelta(days=[15,30,60,90,130][i]),next_adjustment=today+timedelta(days=30),
                    amount=Decimal(1650+350*i))
        for kind in (['Social','Serviço'] if i<4 else ['Social']):
            lift=Lift.objects.create(company=company,building=building,code=f'{kind} 0{1 if kind=="Social" else 2}',
                                      kind=kind,manufacturer='Linha demonstrativa',model='Tração elétrica',stops=12+i,year=2016+i)
            j=len(lifts)
            visit=Preventive.objects.create(company=company,lift=lift,contract=contract,month=month,scheduled=today,
                     technician=visitors['tech'],status='done' if j<6 else 'route' if j==6 else 'scheduled')
            if j<6:
                Order.objects.create(company=company,kind='preventive',building=building,lift=lift,
                                     preventive=visit,technician=visitors['tech'],status='done',finished_at=timezone.now())
            if j in (3,5):
                Preventive.objects.create(company=company,lift=lift,contract=contract,month=previous,
                    scheduled=previous,technician=visitors['tech'],status='late')
            lifts.append(lift)
    Ticket.objects.create(company=company,building=lifts[0].building,lift=lifts[0],priority='emergency',
                          origin='Telefone',description='Porta travada no pavimento térreo',opened_by=visitors['office'])
    target=lifts[2]
    order=Order.objects.filter(company=company,lift=target).first()
    issue=Issue.objects.create(company=company,order=order,lift=target,description='Ajuste do operador de porta',status='quoted')
    Quote.objects.create(company=company,building=target.building,lift=target,issue=issue,valid_until=today+timedelta(days=10),
                         items=[{'description':'Operador de porta','quantity':1,'price':'790.00'}],
                         labor=Decimal(280),total=Decimal(1070),status='sent',sent_at=timezone.now())
    from .extras import generate_charges
    generate_charges(company, month)
    generate_charges(company, previous)
    Charge.objects.filter(company=company, competence=previous).exclude(
        building__name='Edifício Nazaré').update(status='paid', paid_at=timezone.now())
    Charge.objects.filter(company=company, competence=previous,
                          building__name='Edifício Nazaré').update(status='overdue', reminder_stage=2)
    from .routines import generate
    generate(company)
