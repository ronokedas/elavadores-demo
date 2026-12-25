# Vértice Elevadores

Sistema da 4D Tech para apresentar a operação de uma conservadora de elevadores. A demo usa cinco condomínios fictícios de Belém e nove elevadores. Gestor, escritório e técnico usam os mesmos registros, com permissões separadas.

## Apresentação comercial

[Assistir ou baixar o vídeo narrado](static/guia/demonstracao.mp4) · [Manual ilustrado](static/guia/manual.pdf)

Em 1min36s, acompanhe uma falha de porta desde o registro pelo técnico até a ordem de execução aprovada. O vídeo tem locução masculina gerada por IA em português brasileiro. O player da demonstração oferece legendas opcionais em português. Os registros e os valores são fictícios.

## Link principal e materiais de apresentação

Abra [a demonstração sem senha](http://127.0.0.1:8190/demo/) no computador. Se a porta mudou, use a porta de APP_PORT. Para manter o login do apresentador, use uma janela anônima. O [manual em PDF](static/guia/manual.pdf) e o [vídeo em MP4](static/guia/demonstracao.mp4) também estão no topo da página.

O primeiro perfil escolhido cria uma empresa fictícia independente por duas horas. Voltar a `/demo/` com a mesma sessão preserva o cenário. Em **Trocar perfil → Compartilhar sala**, leia o QR Code ou copie o link para colocar outro dispositivo na mesma empresa. Para testar outra empresa, saia da sessão e volte ao link principal. A troca de perfil dá acesso a todos os papéis da demonstração. Use dados fictícios.

O serviço de visitantes `sala` aceita somente links de salas válidas por padrão. Para a futura VPS, a página pública foi preparada em `/demo/`. Habilite `DEMO_ABERTA=1` apenas na instância de visitantes que desejar abrir ao público. Nesse modo a raiz também leva visitantes sem sessão à página inicial. Mantenha o serviço administrativo fora do proxy público. Antes de publicar, configure o domínio permitido, HTTPS com cookies seguros, origem e cabeçalhos do proxy, proteção contra abuso e limites de criação e upload. Valide os links e as verificações de saúde atrás do proxy. A limitação interna por endereço usa cache local de cada processo. A rotina diária desativa as empresas de autoatendimento expiradas e preserva registros e arquivos. Defina a retenção e a limpeza antes de oferecer acesso público contínuo.

## Instalação local

No PowerShell, com Docker Desktop em execução, rode `./scripts/iniciar.ps1`. O script cria `.env` se faltar, usa portas livres e sobe a aplicação pelo Docker Compose. O computador abre `http://localhost:8190` quando essa porta está disponível. Os valores de `APP_PORT`, `LAN_IP` e `LAN_PORT` ficam em `.env`.

Entre com `PRESENTER_EMAIL` e `PRESENTER_PASSWORD` do arquivo local `.env`. Mantenha esse arquivo privado. O instalador gera os segredos automaticamente. A aplicação guarda banco, arquivos e cópias em volumes distintos.

## Apresentação comercial

1. Abra Configurações e aplique a marca da conservadora.
2. Conecte o celular e o computador a uma rede privada que permita comunicação entre aparelhos.
3. Abra Apresentador, inicie a sessão e abra o link no celular. O link vale duas horas e oferece os três perfis fictícios. Para o ensaio, escolha Técnico no celular e acompanhe pelo computador.
4. No painel do gestor, abra a emergência ou destaque a porta no modelo 3D. No celular, conclua uma preventiva e abra o PDF. No computador, confira a ordem e monte uma proposta para a pendência.
5. Na tela do apresentador, encerre o acesso e, se precisar repetir o ensaio, restaure o cenário. A restauração preserva marca, numeração e auditoria.

O acesso administrativo está ligado ao endereço local do computador. A porta da sala na rede privada serve apenas sessões fictícias válidas. Para desativá-la também no Docker após a reunião, rode `docker compose stop sala`. Para uma nova reunião, rode `docker compose start sala`. Se o IP do computador mudar, ajuste `LAN_IP` em `.env` e recrie a sala com `docker compose up -d sala`. A aplicação aceita fotos da galeria. Em HTTP na rede privada, o navegador pode limitar recursos de câmera.

## Manutenção

- Use `docker compose up -d --build --wait` para aplicar uma atualização.
- Use `docker compose logs -f app rotina` para acompanhar o servidor e a rotina diária.
- Rode `docker compose exec -T app python manage.py test` para os testes do Django.
- Com Playwright e Chrome instalados no computador, use `python scripts/verificar_roteiro.py` para testar os materiais, a visita no celular simulado, os PDFs e a aprovação em uma empresa fictícia separada. O teste não altera as salas do apresentador.
- O ensaio administrativo `python scripts/verificar_demo.py` substitui o link do apresentador, conclui uma visita e encerra o acesso. Execute somente fora das apresentações.
- Veja [backup e restauração](docs/backup.md) para comprovar a recuperação em banco e pasta limpos.

A instalação é local. Uma publicação futura precisa de domínio, proxy HTTPS, configuração de sessões seguras e validação no ambiente de destino.

### Criar outro ambiente

Para manter a demonstração de cada empresa separada, crie um ambiente com outro e-mail e escolha a senha durante o comando.

```powershell
docker compose exec app python manage.py criar_empresa --nome "Empresa Exemplo" --email "apresentacao@example.com" --demo
```

Para cadastrar uma empresa operacional com carteira inicialmente vazia, omita `--demo`. Para habilitar recuperação por e-mail, configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` e `FROM_EMAIL` no ambiente autorizado. A instalação local de demonstração não depende de SMTP.

## Roadmap demo (dez/2026) — convencer em 2 minutos

Tela inicial com selo de 20+ anos, implantação presencial em Belém/Ananindeua, WhatsApp visível
e 4 perfis (Técnico, Escritório, Gestor e **Síndico**). O roteiro guiado mostra o progresso
(1 visita → 2 proposta → 3 aprovação do síndico → 4 OS de execução) e termina com CTA no WhatsApp.

- **Portal/link do síndico** (`Portal do síndico` no menu): QR Code por condomínio para abrir
  chamado, acompanhar visitas/chamados, aprovar ou recusar proposta e baixar relatório,
  certificado da cabine e plano da edificação. Link revogável, sem senha.
- **WhatsApp em modo teste** pelo whatsapp-webjs-api do portfólio
  (`POST https://zap.4dtech.com.br/send-message`, só texto): mensagens automáticas apenas
  simulam e registram; envio real só com opt-in explícito na tela, número informado e limite
  anti-spam (3/hora, 20/dia por empresa), controlado por `WHATSAPP_DEMO_REAL`.
- **Certificado de cabine + plano da edificação (PDF)** conforme a Lei Estadual do Pará
  nº 7.393/2010 (revisão periódica, plano por edificação, certificado afixado na cabine).
- **Financeiro simples demonstrativo**: mensalidades geradas dos contratos, Pix/boleto apenas
  simulados (códigos fictícios, sem cobrança real), régua de cobrança em 3 etapas pelo WhatsApp
  em modo teste, inadimplência e exportação CSV para o contador.
- **Deploy da VPS versionado**: `compose.vps.yaml` + `deploy-vps.sh` (backup de código/banco,
  build só do projeto elevadores, conferência da demo e dos vizinhos). Segredos ficam no `.env`
  do servidor (modelo em `.env.example`), nunca no Git.
