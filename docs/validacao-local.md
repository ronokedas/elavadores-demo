# Verificação da instalação local

A aplicação foi instalada em `http://localhost:8190` pelo Docker Compose. A sala de demonstração usa a porta 8191 no endereço privado da máquina e exige link vigente. A data observada na máquina durante os ensaios foi 24 de dezembro de 2026.

| Verificação | Resultado observado |
| --- | --- |
| `docker compose up -d --build --wait` | Aplicação e PostgreSQL saudáveis. Endpoint de saúde respondeu 200. |
| `python scripts/verificar_demo.py` | Sessão de gestor e sessão de técnico separadas, navegação, canvas WebGL, acesso pelo IP privado, restrição aos valores e revogação. |
| Visita com não conformidade e foto | Chromium a 360 px em 2,5 segundos de execução automatizada. O PDF aberto pelos dois perfis tinha o mesmo conteúdo. |
| `python manage.py test --noinput` no contêiner | Cinco testes passaram. Cobertura de importação de 100 condomínios, exportação, isolamento, agenda sem duplicação, restauração de cenário e proposta com PDF, decisão e OS. |
| `python manage.py makemigrations --check --dry-run` | Nenhuma alteração de modelo sem migração. |
| `./scripts/provar_backup.ps1` | Cópia restaurada em banco e pasta temporários. Conferência de 24 tabelas, uma imagem e dois PDFs. |

O resultado de tempo mede cliques automatizados. Para validar a meta comercial, uma pessoa precisa refazer o atendimento com um celular físico na rede da apresentação. O envio de e-mail depende da configuração de SMTP e publicação externa não foi realizada.

[Registro da restauração](prova-backup-20261224T173347757104Z-20261224T173350455Z.txt)

## Teste da entrada guiada e dos materiais

Após a atualização, a suíte Django passou em oito testes com banco descartável. O comando de verificação de migrações não encontrou alterações pendentes. A suíte inclui isolamento entre empresas de autoatendimento, preservação da sala do apresentador, autorização de abertura da página pública e seleção de visitas quando o mês já foi atendido.

O ensaio adicional usa Chrome e Playwright em duas sessões separadas. Ele cria sua própria empresa fictícia, verifica a reprodução do MP4 e a leitura do manual, abre o link da sala pela rede privada em uma janela de 360 px, preserva uma resposta manual durante a simulação de falha, compara os PDFs do relatório em ambos os perfis, gera uma proposta de R$ 300, registra a aprovação e confere a nova ordem na área do técnico sem exposição do valor. Foi verificado também o QR Code da sala do apresentador e o acesso às preventivas atrasadas sem consumir uma visita dessa sala.

Comandos de verificação no diretório do projeto

```powershell
docker compose up -d --build --wait
docker compose exec -T app python manage.py makemigrations --check --dry-run
docker compose run --rm --no-deps -e MEDIA_ROOT=/tmp/elevadores-testes app python manage.py test --noinput
python scripts/verificar_roteiro.py
```

O manual de seis páginas foi renderizado com Poppler. A apresentação em Full HD tem 96 segundos, narração comercial em português brasileiro, textos na tela e legendas opcionais no player. A validação em navegador simula a largura do celular. A conexão de um aparelho físico e a publicação na VPS permanecem fora desse ensaio.
