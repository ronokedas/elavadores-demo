#!/bin/bash
# Deploy da demo pública do Vértice Elevadores na VPS 4D Tech.
# Isolado: mexe só no projeto "elevadores". Não altera Caddy nem outros serviços
# (a rota /elevadores já existe; se sumir, o script para e avisa).
set -euo pipefail
cd "$(dirname "$0")"
TS=$(date +%Y%m%d-%H%M%S)
BACKUP="/home/ubuntu/backups/elevadores-$TS"
mkdir -p "$BACKUP/codigo"
cp -a . "$BACKUP/codigo/" 2>/dev/null || cp -a ./. "$BACKUP/codigo/"
docker exec elevadores-db-1 pg_dump -U elevadores elevadores > "$BACKUP/banco.sql" || true
docker ps --format '{{.Names}} {{.Status}}' > "$BACKUP/containers.txt"
echo "backup: $BACKUP"

if [ ! -f .env ]; then
  echo "ERRO: .env ausente no servidor (segredos não ficam no Git). Crie a partir de .env.example." >&2
  exit 1
fi
grep -q '/elevadores' /opt/sites/4dtech-conversores/Caddyfile || {
  echo "ERRO: rota /elevadores não encontrada no Caddyfile; não vou alterar o proxy automaticamente." >&2
  exit 1
}

docker compose -f compose.yaml -f compose.vps.yaml config -q
docker compose -f compose.yaml -f compose.vps.yaml up -d --build --wait --wait-timeout 900
docker compose -f compose.yaml -f compose.vps.yaml ps

for i in $(seq 1 30); do
  curl -fsS -o /tmp/elev-demo.html -H "Host: www.4dtech.com.br" \
    -H "X-Forwarded-Proto: https" http://127.0.0.1:8191/demo/ && break
  sleep 2
done
echo "sala local /demo/ OK"
curl -sS -o /dev/null -w "publico /elevadores/demo/ HTTP %{http_code}\n" \
  https://www.4dtech.com.br/elevadores/demo/
curl -sS -o /dev/null -w "site principal HTTP %{http_code}\n" https://www.4dtech.com.br/
curl -sS -o /dev/null -w "whatsapp health HTTP %{http_code}\n" https://zap.4dtech.com.br/health
docker ps --format '{{.Names}} {{.Status}}' | grep -E 'elevadores|whatsapp|caddy'
echo "DEPLOY_OK backup=$BACKUP"
