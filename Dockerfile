FROM node:22-alpine AS ui
ARG STATIC_PREFIX=/static
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN ./node_modules/.bin/esbuild *.ts style.css --bundle --minify --format=esm --splitting --target=es2020 --outdir=/assets --public-path=${STATIC_PREFIX} --external:/static/* --external:${STATIC_PREFIX}/* --external:3d/* --external:inter.woff2 && cp node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2 /assets/inter.woff2

FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core postgresql-client-17 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd -u 10001 -m app && mkdir -p /media /backups && chown app:app /media /backups /app
FROM base AS application
COPY --chown=app:app . .
COPY --from=ui --chown=app:app /assets/ /app/static/
USER app
RUN SECRET_KEY=static-build python manage.py collectstatic --noinput --clear
CMD ["sh","scripts/entrypoint.sh"]
