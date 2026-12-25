from functools import wraps

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseNotFound
from django.shortcuts import redirect

from .models import Audit, Presentation, User


def audit(request, obj, action):
    Audit.objects.create(company=request.company, actor=request.user,
                         entity=obj._meta.label, reference=obj.pk, action=action[:240])


def roles(*allowed):
    def decorate(view):
        @wraps(view)
        def run(request, *args, **kwargs):
            if request.user.role not in allowed:
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return run
    return decorate


office_required = roles('owner', 'office')
owner_required = roles('owner')


class AccessMiddleware:
    def __init__(self, response):
        self.response = response

    def __call__(self, request):
        request.company = None
        request.presenter = False
        request.is_demo = False
        return self.response(request)

    def process_view(self, request, view, args, kwargs):
        name = request.resolver_match.url_name
        public = {'demo', 'health', 'intro', 'client_portal', 'client_document', 'client_certificate', 'client_plan'}
        if not settings.LAN_ONLY:
            public |= {'login', 'password_reset', 'password_reset_done', 'password_reset_confirm', 'password_reset_complete'}
        state = request.session.get('presentation')
        if state:
            room = Presentation.objects.select_related('company').filter(pk=state['id']).first()
            if room and room.live and room.version == state['version']:
                request.room = room
                visitor = User.objects.filter(pk=state.get('visitor'), company=room.company,
                                              guest=True, is_active=True).first()
                if visitor:
                    request.user = visitor
                    request.company = room.company
                    request.is_demo = True
            else:
                request.session.flush()
        if not settings.LAN_ONLY and not state and request.user.is_authenticated and not request.user.guest:
            if request.user.company.active:
                request.company = request.user.company
                request.presenter = request.user.host
        if name in public:
            return None
        if request.company is None:
            if settings.LAN_ONLY and settings.DEMO_ABERTA and name == 'dashboard':
                return redirect('intro')
            return HttpResponseNotFound('Apresentação indisponível.') if settings.LAN_ONLY else redirect('login')
        if request.is_demo and name in {'presenter', 'login', 'team_new', 'team_user', 'import_csv', 'export_csv'}:
            raise PermissionDenied


def context(request):
    return {'company': request.company, 'presenter': request.presenter, 'is_demo': request.is_demo,
            'cta': settings.WHATSAPP_CTA_NUMBER}
