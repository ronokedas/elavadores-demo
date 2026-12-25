from pathlib import Path
import os

BASE_DIR=Path(__file__).resolve().parent.parent
SECRET_KEY=os.environ['SECRET_KEY']
DEBUG=False
LAN_ONLY=os.getenv('LAN_ONLY')=='1'
DEMO_ABERTA=os.getenv('DEMO_ABERTA')=='1'
LAN_IP=os.getenv('LAN_IP','127.0.0.1')
LAN_PORT=int(os.getenv('LAN_PORT','8191'))
ALLOWED_HOSTS=['127.0.0.1','localhost',LAN_IP]+[x for x in os.getenv('ALLOWED_DOMAINS','').split(',') if x]
INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','django.contrib.sessions','django.contrib.messages','django.contrib.staticfiles','core']
MIDDLEWARE=['django.middleware.security.SecurityMiddleware','whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware','django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware','django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware','django.middleware.clickjacking.XFrameOptionsMiddleware',
    'core.access.AccessMiddleware']
ROOT_URLCONF='elevadores.urls'
TEMPLATES=[{'BACKEND':'django.template.backends.django.DjangoTemplates','DIRS':[BASE_DIR/'templates'],'APP_DIRS':True,
 'OPTIONS':{'context_processors':['django.template.context_processors.request','django.contrib.auth.context_processors.auth',
 'django.contrib.messages.context_processors.messages','core.access.context']}}]
WSGI_APPLICATION='elevadores.wsgi.application'
DATABASES={'default':{'ENGINE':'django.db.backends.postgresql','HOST':os.getenv('POSTGRES_HOST','db'),'PORT':5432,
 'NAME':os.getenv('POSTGRES_DB','elevadores'),'USER':os.getenv('POSTGRES_USER','elevadores'),'PASSWORD':os.getenv('POSTGRES_PASSWORD','')}}
AUTH_USER_MODEL='core.User'
AUTH_PASSWORD_VALIDATORS=[{'NAME':'django.contrib.auth.password_validation.'+v} for v in ('UserAttributeSimilarityValidator','MinimumLengthValidator','CommonPasswordValidator','NumericPasswordValidator')]
LANGUAGE_CODE='pt-br'
TIME_ZONE='America/Fortaleza'
USE_TZ=True
DEFAULT_AUTO_FIELD='django.db.models.BigAutoField'
STATIC_URL='/static/'
STATIC_ROOT=BASE_DIR/'collected'
STATICFILES_DIRS=[BASE_DIR/'static']
MEDIA_ROOT=Path(os.getenv('MEDIA_ROOT','/media'))
SESSION_COOKIE_AGE=28800
SESSION_COOKIE_NAME='vertice_demo' if LAN_ONLY else 'vertice_local'
CSRF_COOKIE_NAME='vertice_csrf_demo' if LAN_ONLY else 'vertice_csrf'
SESSION_COOKIE_SAMESITE='Lax'
SECURE_REFERRER_POLICY='same-origin'
SECURE_SSL_REDIRECT=CSRF_COOKIE_SECURE=SESSION_COOKIE_SECURE=os.getenv("HTTPS")=="1"
DATA_UPLOAD_MAX_MEMORY_SIZE=12*1024*1024
DATA_UPLOAD_MAX_NUMBER_FILES=8
EMAIL_HOST=os.getenv('SMTP_HOST','')
EMAIL_PORT=int(os.getenv('SMTP_PORT','587'))
EMAIL_USE_TLS=True
EMAIL_HOST_USER=os.getenv('SMTP_USER','')
EMAIL_HOST_PASSWORD=os.getenv('SMTP_PASSWORD','')
DEFAULT_FROM_EMAIL=os.getenv('FROM_EMAIL', EMAIL_HOST_USER)
LOGIN_URL='/login/'
# WhatsApp demonstrativo (whatsapp-webjs-api do portfólio). Envio real só com opt-in
# explícito na tela e WHATSAPP_DEMO_REAL=1; caso contrário, apenas simula e registra.
WHATSAPP_API_URL=os.getenv('WHATSAPP_API_URL','https://zap.4dtech.com.br/send-message')
WHATSAPP_DEMO_REAL=os.getenv('WHATSAPP_DEMO_REAL')=='1'
WHATSAPP_CTA_NUMBER=os.getenv('WHATSAPP_CTA_NUMBER','5591989340275')
# Prefixo público opcional (ex.: /elevadores atrás do proxy da VPS).
SCRIPT_PREFIX=os.getenv('SCRIPT_PREFIX','').rstrip('/')
if SCRIPT_PREFIX:
    FORCE_SCRIPT_NAME=SCRIPT_PREFIX
    STATIC_URL=SCRIPT_PREFIX+'/static/'
    LOGIN_URL=SCRIPT_PREFIX+'/login/'
    SESSION_COOKIE_PATH=SCRIPT_PREFIX+'/'
    CSRF_COOKIE_PATH=SCRIPT_PREFIX+'/'
    SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO','https')
    USE_X_FORWARDED_HOST=True
    CSRF_TRUSTED_ORIGINS=[x for x in os.getenv('CSRF_TRUSTED_ORIGINS','').split(',') if x]
