# Backup e recuperação

A rotina diária chama `backup`. Cada execução concluída publica uma pasta em
`/backups` no volume `copias`, separado de `banco` e `documentos`. O ID
representa o horário UTC de início. A pasta contém `banco.dump` (PostgreSQL 17),
`media/` e `manifesto.json` com contagens e hashes SHA-256. Pastas
`.parcial-*` são incompletas. A cópia inclui todas as empresas. Para reiniciar
apenas o cenário de demonstração, use o painel do apresentador.

## Conferir e ensaiar

Na raiz do projeto com os serviços em execução, use PowerShell.

```powershell
docker compose logs --tail 50 rotina
docker compose exec -T app ls -1 /backups
.\scripts\provar_backup.ps1
```

O script cria uma cópia e testa a recuperação. Para conferir uma cópia diária
específica, substitua o ID de exemplo pelo nome da pasta desejada.

```powershell
$id = '20261224T172308823461Z'
.\scripts\provar_backup.ps1 -IdBackup $id
```

Cada prova cria um banco vazio a partir de `template0` no mesmo servidor e
uma pasta temporária no contêiner. O comando compara o hash do dump, todas as
linhas das tabelas públicas e todos os arquivos, inclusive fotos e PDFs.
Confere também cada referência de arquivo dos modelos. Em seguida revoga
sessões e apresentações apenas na cópia. A prova remove o banco e a pasta
temporários e registra o sucesso em `docs/prova-backup-*.txt`. Confira as
quantidades de imagens e PDFs para identificar o que foi efetivamente testado.
Se houver erro, verifique o espaço, a permissão de criar bancos e a integridade
dos arquivos. Repita com outra cópia se necessário.

O banco e o inventário usam o mesmo snapshot. A mídia é copiada depois.
Para uma cópia manual durante manutenção, pause os envios e exclusões de
arquivos até concluir. Uma referência ausente impede a publicação da cópia.

## Recuperar após falha

Use apenas cópias de procedência confiável. Os hashes detectam corrupção
acidental. Um dump adulterado pode executar SQL e o manifesto pode ser alterado.
Mantenha a versão do aplicativo compatível com a cópia e preserve em local
seguro o `.env`, as credenciais e as chaves da instalação.

1. Selecione o ID e faça a prova acima. Em uma instalação vazia com a cópia
   já presente no volume `copias`, inicie somente `db` e use o comando de
   restauração abaixo com `--prova` no lugar de `--banco recuperacao_01`.
2. Interrompa as gravações. Restaure para um nome inédito com prefixo
   `recuperacao_`. O comando não substitui bancos nem pastas existentes.

```powershell
docker compose stop rotina sala app
docker compose up -d --wait db
docker compose run --rm --no-deps app python manage.py restaurar $id --banco recuperacao_01
```

3. Salve o trecho abaixo em `compose.recuperacao.yaml`. Ele configura os três
   serviços para usar o banco recuperado e um volume de mídia novo. Preserve
   o arquivo Compose original para poder voltar atrás.

```yaml
x-recuperado: &recuperado
  environment:
    POSTGRES_DB: recuperacao_01
    MEDIA_ROOT: /media/restaurada
  volumes:
    - documentos_recuperados_01:/media
services:
  app: *recuperado
  rotina: *recuperado
  sala: *recuperado
volumes:
  documentos_recuperados_01:
```

4. Copie os arquivos para o novo volume. O comando falha se a pasta de destino
   já existir. Valide os cadastros, fotos, PDFs e numeração antes de reabrir
   o acesso. Inicie uma nova apresentação se necessário.

```powershell
$opcoes = @('-f','compose.yaml','-f','compose.recuperacao.yaml')
docker compose @opcoes run --rm --no-deps app python -c "from shutil import copytree; copytree('/backups/recuperacao_01/media','/media/restaurada')"
docker compose @opcoes up -d --wait app
docker compose @opcoes up -d rotina sala
```

Continue usando `docker compose @opcoes` em reinícios e atualizações até
incorporar a configuração recuperada à instalação. Para voltar à origem,
antes de aceitar novas gravações, rode `docker compose @opcoes stop rotina sala app`
e depois `docker compose -f compose.yaml up -d`. Dados gravados após a troca
permanecem no novo banco e volume.

## Proteção das cópias

O volume local continua sujeito à perda do computador. Exporte regularmente
cópias completas para armazenamento externo protegido e cifrado. Com `$id`
definido como acima e uma pasta de destino inédita, use
`docker compose cp "app:/backups/$id" "D:\Cofre\$id"` ajustando a unidade.
Para importar, disponibilize a pasta completa com o mesmo ID no volume
`copias`, legível pelo usuário da aplicação. Monitore espaço e retenção.
Não há expurgo automático. Evite `docker compose down -v`, que remove os
volumes locais, inclusive as cópias.
