import secrets
from django.contrib.auth.models import AbstractUser
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

def checklist():
    return ['Casa de máquinas','Quadro de comando','Máquina e freio','Cabos de tração',
            'Limitador de velocidade','Guias e lubrificação','Portas de pavimento','Porta de cabine',
            'Botoeiras','Nivelamento','Iluminação e ventilação da cabine','Alarme e interfone',
            'Poço e para-choques','Limpeza geral']

def alert_days():
    return [60,30,15]

def file_path(obj, filename):
    key = obj.pk if isinstance(obj, Company) else obj.company_id
    return f"empresas/{key}/{secrets.token_hex(18)}.{filename.rsplit('.',1)[-1].lower()[:6]}"

def string(size=200, **kwargs):
    return models.CharField(max_length=size, blank=True, **kwargs)

def link(to, optional=False):
    return models.ForeignKey(to,on_delete=models.PROTECT,blank=optional,null=optional)

def money():
    return models.DecimalField(max_digits=14,decimal_places=2,default=0)

def state(**choices):
    return models.CharField(max_length=32, choices=list(choices.items()), default=next(iter(choices)))

class Company(models.Model):
    name=models.CharField(max_length=100)
    legal_name=string()
    logo=models.ImageField(upload_to=file_path,blank=True)
    primary=string(7,default='#00796f')
    secondary=string(7,default='#071a2c')
    document=string(32)
    phone=string(32)
    email=models.EmailField(blank=True)
    address=string(300)
    engineer=string()
    registration=string(60)
    report_text=models.TextField(blank=True)
    checklist=models.JSONField(default=checklist)
    signature_required=models.BooleanField(default=False)
    alert_days=models.JSONField(default=alert_days)
    quote_validity=models.PositiveIntegerField(default=15)
    interval=models.PositiveIntegerField(default=1)
    demo=models.BooleanField(default=False)
    active=models.BooleanField(default=True)
    created_at=models.DateTimeField(auto_now_add=True)
    def __str__(self): return self.name

class User(AbstractUser):
    company=link(Company)
    phone=string(32)
    role=state(tech='Técnico',office='Escritório',owner='Gestor')
    class Meta:
        constraints=[models.UniqueConstraint(models.functions.Lower('email'),condition=~Q(email=''),name='email_unico')]
    host=models.BooleanField(default=False)
    guest=models.BooleanField(default=False)
    def __str__(self): return self.get_full_name() or self.username

class Record(models.Model):
    company=models.ForeignKey(Company,on_delete=models.PROTECT,related_name="+")
    active=models.BooleanField(default=True)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta: abstract=True

class Building(Record):
    name=models.CharField(max_length=160)
    address=string(300)
    district=string(100)
    city=string(100,default='Belém')
    manager=string()
    manager_phone=string(32)
    manager_email=models.EmailField(blank=True)
    caretaker=string()
    caretaker_phone=string(32)
    notes=models.TextField(blank=True)
    def __str__(self): return self.name

class Lift(Record):
    building=link(Building)
    code=models.CharField(max_length=80)
    kind=string(80,default='Social')
    manufacturer=string()
    model=string()
    capacity=models.PositiveIntegerField(default=600)
    stops=models.PositiveIntegerField(default=10)
    year=models.PositiveIntegerField(null=True,blank=True)
    serial=string()
    notes=models.TextField(blank=True)
    def __str__(self): return f'{self.building} · {self.code}'
    class Meta:
        constraints=[models.UniqueConstraint(fields=['building','code'],condition=Q(active=True),name='lift_code')]

class Contract(Record):
    building=link(Building)
    start=models.DateField()
    end=models.DateField()
    amount=money()
    due_day=models.PositiveSmallIntegerField(default=10)
    notes=models.TextField(blank=True)
    adjustment_index=string(80,default='IPCA')
    next_adjustment=models.DateField()
    interval=models.PositiveSmallIntegerField(default=1)
    status=state(active='Ativo',ended='Encerrado',suspended='Suspenso')
    def __str__(self): return f'{self.building} · {self.end:%d/%m/%Y}'

class Preventive(Record):
    lift=link(Lift)
    contract=link(Contract)
    month=models.DateField()
    scheduled=models.DateField()
    technician=link(User,True)
    status=state(scheduled='Agendada',route='Em rota',done='Feita',late='Atrasada',canceled='Cancelada')
    class Meta:
        constraints=[models.UniqueConstraint(fields=['lift','month'],name='preventive_month')]
    def __str__(self): return f'{self.lift} · {self.month:%m/%Y}'

class Ticket(Record):
    building=link(Building)
    lift=link(Lift,True)
    origin=string(64)
    description=models.TextField()
    priority=state(normal='Normal',high='Alta',emergency='Emergência')
    status=state(open='Aberto',service='Em atendimento',resolved='Resolvido',canceled='Cancelado')
    opened_by=link(User)
    resolved_at=models.DateTimeField(null=True,blank=True)
    reason=models.TextField(blank=True)
    def __str__(self): return f'{self.building} · {self.description[:50]}'

class Counter(Record):
    kind=models.CharField(max_length=40)
    value=models.PositiveBigIntegerField(default=0)
    class Meta: unique_together=('company','kind')

class Numbered(Record):
    number=models.PositiveBigIntegerField(editable=False)
    class Meta: abstract=True
    def save(self,*args,**kwargs):
        if not self._state.adding: return super().save(*args,**kwargs)
        kind=self._meta.model_name
        if kind=='document': kind+='-'+self.kind
        with transaction.atomic():
            counter,_=Counter.objects.select_for_update().get_or_create(company_id=self.company_id,kind=kind)
            counter.value+=1
            counter.save(update_fields=['value'])
            self.number=counter.value
            return super().save(*args,**kwargs)
    def __str__(self): return f'#{self.number:05d}' if self.number else 'Novo'

class Order(Numbered):
    kind=state(preventive='Preventiva',corrective='Corretiva',emergency='Emergência',inspection='Inspeção',execution='Execução')
    building=link(Building)
    lift=link(Lift)
    technician=link(User,True)
    ticket=link(Ticket,True)
    preventive=link(Preventive,True)
    status=state(open='Aberta',working='Em atendimento',signature='Aguardando assinatura',done='Concluída',canceled='Cancelada')
    started_at=models.DateTimeField(null=True,blank=True)
    finished_at=models.DateTimeField(null=True,blank=True)
    description=models.TextField(blank=True)
    checklist=models.JSONField(default=list,blank=True)
    receiver=string()
    signature=models.TextField(blank=True)
    absence=models.TextField(blank=True)
    situation=state(released='Liberado',restricted='Liberado com restrição',stopped='Parado')
    next_action=models.TextField(blank=True)
    notes=models.TextField(blank=True)
    class Meta: unique_together=('company','number')

class Photo(Record):
    order=link(Order)
    image=models.ImageField(upload_to=file_path)

class Issue(Record):
    order=link(Order)
    lift=link(Lift)
    description=models.TextField()
    severity=string(50,default='Normal')
    status=state(open='Aberta',quoted='Orçada',approved='Aprovada',executed='Executada',refused='Recusada')
    item=string(300)
    def __str__(self): return self.description[:100]

class Quote(Numbered):
    building=link(Building)
    lift=link(Lift)
    issue=link(Issue,True)
    items=models.JSONField(default=list)
    labor=money()
    total=money()
    deadline=string()
    valid_until=models.DateField()
    terms=models.TextField(blank=True)
    status=state(draft='Rascunho',sent='Enviada',approved='Aprovada',refused='Recusada',expired='Expirada')
    sent_at=models.DateTimeField(null=True,blank=True)
    decided_at=models.DateTimeField(null=True,blank=True)
    reason=models.TextField(blank=True)
    execution_order=link(Order,True)
    class Meta: unique_together=('company','number')

class Document(Numbered):
    kind=state(report='Relatório',quote='Proposta',certificate='Certificado de cabine',plan='Plano da edificação')
    order=link(Order,True)
    quote=link(Quote,True)
    building=link(Building,True)
    lift=link(Lift,True)
    file=models.FileField(upload_to=file_path)
    author=link(User,True)
    class Meta:
        constraints=[
            models.UniqueConstraint(fields=['company','kind','number'],name='doc_num'),
            models.UniqueConstraint(fields=['order','kind'],condition=Q(active=True),name='doc_current_order'),
            models.UniqueConstraint(fields=['quote','kind'],condition=Q(active=True),name='doc_current_quote'),
            models.UniqueConstraint(fields=['building','kind'],condition=Q(active=True,kind='plan'),name='doc_current_plan')]

class Alert(Record):
    kind=state(contract='Vencimento',adjustment='Reajuste',late='Preventiva atrasada',quote='Proposta expirando')
    contract=link(Contract,True)
    preventive=link(Preventive,True)
    quote=link(Quote,True)
    event_date=models.DateField()
    days=models.IntegerField()
    status=state(open='Aberto',seen='Visto',resolved='Resolvido')
    class Meta:
        constraints=[models.UniqueConstraint(fields=['company','kind','contract','preventive','quote','event_date','days'],nulls_distinct=False,name='unique_alert')]

class Audit(Record):
    actor=link(User,True)
    action=string(240)
    entity=string(80)
    reference=models.BigIntegerField()

class Presentation(Record):
    self_service=models.BooleanField(default=False)
    token=models.CharField(max_length=96,unique=True,default=secrets.token_urlsafe)
    expires=models.DateTimeField()
    version=models.PositiveIntegerField(default=1)
    @property
    def live(self): return self.active and self.expires>timezone.now() and self.company.demo and self.company.active


class ClientLink(Record):
    """Link público e revogável do portal do síndico (demo: dados fictícios)."""
    building=link(Building)
    presentation=models.ForeignKey('Presentation',on_delete=models.SET_NULL,null=True,blank=True,related_name='+')
    token=models.CharField(max_length=64,unique=True,default=secrets.token_urlsafe)
    expires=models.DateTimeField()
    @property
    def live(self): return self.active and self.expires>timezone.now() and self.company.active

class Charge(Record):
    """Mensalidade demonstrativa: Pix/boleto apenas simulados, sem cobrança real."""
    contract=link(Contract)
    building=link(Building)
    competence=models.DateField()
    due=models.DateField()
    amount=money()
    method=state(pix='Pix (simulado)',boleto='Boleto (simulado)')
    status=state(open='Em aberto',paid='Pago (simulado)',overdue='Vencido',canceled='Cancelado')
    paid_at=models.DateTimeField(null=True,blank=True)
    code=string(300)
    reminder_stage=models.PositiveSmallIntegerField(default=0)
    last_reminder=models.DateTimeField(null=True,blank=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['contract','competence'],condition=Q(active=True),name='charge_competence')]

class MessageLog(Record):
    building=link(Building,True)
    channel=string(32,default='whatsapp')
    kind=string(64)
    destination=string(32)
    status=state(simulated='Simulada (teste)',sent='Enviada (teste)',failed='Falhou',blocked='Bloqueada')
    detail=string(300)
