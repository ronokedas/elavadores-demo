from base64 import b64encode
from datetime import timedelta
from io import BytesIO

import qrcode

from django.conf import settings
from django.contrib.auth import login, logout
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.db.models import F, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .access import audit
from .models import Company
from .models import Building, Contract, Issue, Lift, Order, Photo, Presentation, Preventive, Quote, Ticket, User


def health(request):
    with connection.cursor() as cursor:
        cursor.execute('SELECT 1')
    return HttpResponse('ok')


@never_cache
@require_http_methods(['GET', 'POST'])
def login_view(request):
    if settings.LAN_ONLY:
        raise PermissionDenied
    error = ''
    if request.method == 'POST':
        key = 'login:' + request.META.get('REMOTE_ADDR', '')
        attempts = cache.get(key, 0)
        if attempts >= 10:
            error = 'Aguarde alguns minutos e tente novamente.'
        else:
            email = request.POST.get('email', '').strip()[:254]
            user = User.objects.filter(email__iexact=email, guest=False, is_active=True, company__active=True).first() if email else None
            password = request.POST.get('password', '')
            if user and user.check_password(password):
                cache.delete(key)
                request.session.flush()
                login(request, user, backend='django.contrib.auth.backends.ModelBackend')
                return redirect('dashboard')
            if user is None:
                from django.contrib.auth.hashers import make_password
                make_password(password)
            cache.set(key, attempts + 1, 300)
            error = 'E-mail ou senha inválidos.'
    return render(request, 'login.html', {'error': error})


@require_POST
def logout_view(request):
    restart = request.is_demo and request.room.self_service and (not settings.LAN_ONLY or settings.DEMO_ABERTA)
    logout(request)
    if restart:
        return redirect('intro')
    return redirect('login') if not settings.LAN_ONLY else HttpResponse('Sessão encerrada.')


def demo_agenda(technician):
    """Use uma visita disponível mesmo depois de a equipe testar toda a agenda do mês."""
    pending = Preventive.objects.filter(company=technician.company, active=True).filter(
        Q(technician=technician) | Q(technician=None))
    month = timezone.localdate().replace(day=1)
    path = reverse('preventive_list')
    for status in ('scheduled', 'route', 'late'):
        candidates = pending.filter(status=status)
        if status != 'late':
            candidates = candidates.filter(month=month)
        if candidates.exists():
            return path+'?status='+status
    return ''


def invitation_qr(url):
    if not url:
        return ''
    png = BytesIO()
    qrcode.make(url, box_size=6).save(png, format='PNG')
    return 'data:image/png;base64,' + b64encode(png.getvalue()).decode('ascii')


def landing(request):
    if request.company is not None or request.is_demo:
        return dashboard(request)
    return render(request, 'landing.html', {'cta': settings.WHATSAPP_CTA_NUMBER})


def welcome(request, room=None):
    link = ''
    if room and request.is_demo and request.room.pk == room.pk:
        path = reverse('demo', args=[room.token])
        link = request.build_absolute_uri(path) if settings.LAN_ONLY else f'http://{settings.LAN_IP}:{settings.LAN_PORT}{path}'
    return render(request, 'welcome.html', {'demo_company': room.company if room else None,
                  'session_room': room, 'invite': link, 'invite_qr': invitation_qr(link),
                  'cta': settings.WHATSAPP_CTA_NUMBER})


@never_cache
@require_http_methods(['GET', 'POST'])
def intro(request):
    """Ponto de entrada estável. A sala do apresentador continua privada."""
    if settings.LAN_ONLY and not settings.DEMO_ABERTA:
        raise Http404
    if request.is_demo:
        return demo(request, request.room.token)
    if request.method == 'GET':
        return welcome(request)
    if request.POST.get('role') not in ('owner', 'office', 'tech', 'sindico'):
        raise Http404
    from .scenario import seed
    key = 'new-demo:' + request.META.get('REMOTE_ADDR', '')
    if not cache.add(key, 1, 600) and cache.incr(key) > 20:
        return HttpResponse('Muitos testes iniciados. Tente novamente em dez minutos.', status=429)
    with transaction.atomic():
        company = Company.objects.create(name='Vértice Elevadores', demo=True)
        seed(company)
        room = Presentation.objects.create(company=company, self_service=True,
                                           expires=timezone.now()+timedelta(hours=2))
    return demo(request, room.token)


@never_cache
@require_http_methods(['GET', 'POST'])
def demo(request, token):
    room = get_object_or_404(Presentation.objects.select_related('company'), token=token, active=True)
    if not room.live:
        return HttpResponse('O link da apresentação expirou.', status=410)
    if request.method == 'POST':
        role = request.POST.get('role')
        if role == 'sindico':
            from .extras import get_client_link
            from .models import Building
            quote_id = request.POST.get('quote', '')
            building = None
            if quote_id.isascii() and quote_id.isdigit() and len(quote_id) <= 18:
                proposal = Quote.objects.filter(company=room.company, active=True, pk=quote_id).first()
                building = proposal.building if proposal else None
            building = building or Building.objects.filter(
                company=room.company, active=True).order_by('pk').first()
            if not building:
                raise Http404
            request.session.flush()
            office = get_object_or_404(User, company=room.company, guest=True,
                                       is_active=True, role='office')
            request.session['presentation'] = {'id': room.pk, 'version': room.version,
                                               'visitor': office.pk}
            request.session.set_expiry(max(1, int((room.expires-timezone.now()).total_seconds())))
            link = get_client_link(request, building)
            if link.presentation_id != room.pk:
                link.presentation = room
                link.save(update_fields=['presentation'])
            return redirect('client_portal', token=link.token)
        visitor = get_object_or_404(User, company=room.company, guest=True, is_active=True, role=role)
        request.session.flush()
        request.session['presentation'] = {'id': room.pk, 'version': room.version, 'visitor': visitor.pk}
        request.session.set_expiry(max(1, int((room.expires-timezone.now()).total_seconds())))
        if role == 'tech' and request.POST.get('tour'):
            return redirect(demo_agenda(visitor) or 'dashboard')
        quote_id = request.POST.get('quote', '')
        if role == 'owner' and quote_id.isascii() and quote_id.isdigit() and len(quote_id) <= 18:
            proposal = get_object_or_404(Quote, company=room.company, active=True, pk=quote_id)
            return redirect('quote', pk=proposal.pk)
        return redirect('dashboard')
    return welcome(request, room)


def switch_role(request):
    if not request.is_demo:
        raise PermissionDenied
    return redirect('demo', token=request.room.token)


@never_cache
@require_http_methods(['GET', 'POST'])
def presenter(request):
    if not request.presenter or not request.company.demo or settings.LAN_ONLY:
        raise PermissionDenied
    from .scenario import clear, seed
    company = request.company
    now = timezone.now()
    if request.method == 'POST':
        action = request.POST.get('action')
        with transaction.atomic():
            company.__class__.objects.select_for_update().get(pk=company.pk)
            rooms = Presentation.objects.filter(company=company, active=True)
            if action == 'start':
                rooms.update(active=False)
                Presentation.objects.create(company=company, expires=now+timedelta(hours=2))
            elif action == 'end':
                rooms.update(active=False)
            elif action in ('reset', 'clear') and request.POST.get('confirm') == 'yes':
                rooms.update(version=F('version') + 1)
                clear(company)
                if action == 'reset':
                    seed(company)
            else:
                raise PermissionDenied
            audit(request, company, 'Apresentação: ' + action)
        return redirect('presenter')
    room = Presentation.objects.filter(company=company, active=True, expires__gt=now).first()
    link = 'http://'+settings.LAN_IP+':'+str(settings.LAN_PORT)+reverse('demo', args=[room.token]) if room else ''
    return render(request, 'presenter.html', {'room': room, 'link': link, 'invite_qr': invitation_qr(link)})


@never_cache
def photo(request, pk):
    photos = Photo.objects.filter(company=request.company, active=True, order__active=True)
    if request.user.role == 'tech':
        photos = photos.filter(Q(order__technician=request.user) | Q(order__technician=None))
    obj = get_object_or_404(photos, pk=pk)
    return FileResponse(obj.image.open('rb'), content_type='image/jpeg')


@never_cache
def dashboard(request):
    company = request.company
    def records(model):
        return model.objects.filter(company=company, active=True)
    today = timezone.localdate()
    if request.user.role == 'tech':
        orders = records(Order).filter(Q(technician=request.user) | Q(technician=None)).exclude(status__in=['done','canceled'])
        return render(request, 'dashboard.html', {'today': today,
            'agenda_url': demo_agenda(request.user) if request.is_demo else '',
            'orders': orders.select_related('lift','building')[:25]})
    tickets = records(Ticket).filter(status__in=['open','service']).select_related('building','lift')
    urgent = tickets.filter(priority='emergency').first()
    overdue = records(Preventive).filter(status='late')
    expiring = records(Contract).filter(status='active',end__range=(today,today+timedelta(days=60))).order_by('end')
    last_contract = expiring.first()
    monthly = records(Preventive).filter(month=today.replace(day=1)).exclude(status='canceled')
    total, done = monthly.count(), monthly.filter(status='done').count()
    counts = {'lifts': records(Lift).count(), 'buildings': records(Building).count(),
              'late': overdue.count(), 'contracts': expiring.count(), 'total': total, 'done': done,
              'percent': round(100*done/total) if total else 0, 'tickets': tickets.count(),
              'quotes': records(Quote).filter(status='sent').count()}
    counts.update({key: tickets.filter(priority=key).count() for key in ('normal','high','emergency')})
    return render(request, 'dashboard.html', {'counts':counts,'today':today,'urgent':urgent,
                  'overdue':overdue.select_related('lift__building').first(),'expiring':last_contract,
                  'days_left':(last_contract.end-today).days if last_contract else None,
                  'featured':(urgent.lift if urgent else None) or records(Lift).select_related('building').first(),
                  'door_fault':bool(urgent and 'porta' in urgent.description.lower()),
                  'issues':records(Issue).filter(status='open').select_related('lift','order').order_by('-pk')[:5]})
