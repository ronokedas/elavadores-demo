from django.conf import settings
from django.contrib.auth import views as auth
from django.urls import include, path

from core import portal

urlpatterns = [
    path('', portal.dashboard, name='dashboard'),
    path('saude/', portal.health, name='health'),
    path('login/', portal.login_view, name='login'),
    path('sair/', portal.logout_view, name='logout'),
    path('apresentador/', portal.presenter, name='presenter'),
    path('demo/', portal.intro, name='intro'),
    path('demo/<str:token>/', portal.demo, name='demo'),
    path('perfil/', portal.switch_role, name='switch_role'),
    path('fotos/<int:pk>/', portal.photo, name='photo'),
    path('', include('core.portfolio')),
    path('', include('core.operations')),
    path('', include('core.commercial')),
    path('', include('core.extras')),
]

if settings.EMAIL_HOST and not settings.LAN_ONLY:
    urlpatterns += [
        path('recuperar/', auth.PasswordResetView.as_view(template_name='password_reset.html',
             email_template_name='password_reset_email.txt', subject_template_name='password_reset_subject.txt'), name='password_reset'),
        path('recuperar/enviado/', auth.PasswordResetDoneView.as_view(template_name='password_reset.html'), name='password_reset_done'),
        path('recuperar/<uidb64>/<token>/', auth.PasswordResetConfirmView.as_view(template_name='password_reset.html'), name='password_reset_confirm'),
        path('recuperar/concluido/', auth.PasswordResetCompleteView.as_view(template_name='password_reset.html'), name='password_reset_complete'),
    ]
