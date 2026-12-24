import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import FileField
from psycopg import sql


ROOT = Path("/backups")


def connect(database, *, autocommit=False):
    db = settings.DATABASES["default"]
    return psycopg.connect(
        dbname=database, host=db["HOST"], port=db["PORT"] or 5432,
        user=db["USER"], password=db["PASSWORD"], autocommit=autocommit,
    )


def pg(tool, database, *args):
    db = settings.DATABASES["default"]
    env = dict(os.environ, PGHOST=db["HOST"], PGPORT=str(db["PORT"] or 5432),
               PGUSER=db["USER"], PGPASSWORD=db["PASSWORD"], PGDATABASE=database)
    try:
        subprocess.run([tool, "--no-password", *args], env=env, check=True,
                       stdin=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as exc:
        raise CommandError(f"{tool} falhou (código {exc.returncode}).") from exc


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def copy_media(source, target):
    # Descobrir os caminhos na árvore física. Nunca usar o manifesto como destino.
    files = {}

    def visit(folder, output):
        if folder.is_symlink() or not folder.is_dir():
            raise CommandError("Diretório de mídia inválido.")
        output.mkdir(mode=0o700)
        for item in folder.iterdir():
            dest = output / item.name
            if item.is_symlink():
                raise CommandError("Link simbólico na mídia.")
            if item.is_dir():
                visit(item, dest)
            elif item.is_file():
                shutil.copyfile(item, dest)
                files[item.relative_to(source).as_posix()] = digest(dest)
            else:
                raise CommandError("Tipo de arquivo inválido na mídia.")

    visit(source, target)
    return files


def inventory(conn, files):
    tables = {}
    names = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()
    for (name,) in names:
        # Ordem estável mesmo para tabelas sem coluna id, como django_session.
        query = sql.SQL(
            'COPY (SELECT t.* FROM public.{} t ORDER BY t::text COLLATE "C") TO STDOUT'
        ).format(sql.Identifier(name))
        checksum = hashlib.sha256()
        count = 0
        with conn.cursor() as cursor, cursor.copy(query) as rows:
            for row in rows:
                checksum.update(row)
                count += 1
        tables[name] = {"linhas": count, "sha256": checksum.hexdigest()}
    if "django_migrations" not in tables:
        raise CommandError("Banco sem migrações do Django.")
    for model in apps.get_app_config("core").get_models():
        for field in model._meta.local_fields:
            if isinstance(field, FileField):
                query = sql.SQL("SELECT {} FROM public.{}").format(
                    sql.Identifier(field.column), sql.Identifier(model._meta.db_table)
                )
                if any(name and name not in files for (name,) in conn.execute(query)):
                    raise CommandError(f"Arquivo ausente em {model.__name__}.{field.name}.")
    return tables


class Command(BaseCommand):
    help = "Salva banco e mídia em /backups e imprime o ID da cópia."

    def handle(self, *args, **options):
        database = settings.DATABASES["default"]["NAME"]
        media = Path(settings.MEDIA_ROOT)
        if ROOT.resolve().is_relative_to(media.resolve()) or media.resolve().is_relative_to(ROOT.resolve()):
            raise CommandError("Separe os volumes de cópias e de mídia.")
        ROOT.mkdir(mode=0o700, exist_ok=True)
        key = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        with tempfile.TemporaryDirectory(dir=ROOT, prefix=".parcial-") as work:
            folder = Path(work)
            dump = folder / "banco.dump"
            with connect(database) as conn:
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                snapshot = conn.execute("SELECT pg_export_snapshot()").fetchone()[0]
                pg("pg_dump", database, "-Fc", "--snapshot", snapshot, "--file", dump)
                files = copy_media(media, folder / "media")
                tables = inventory(conn, files)
            manifest = {"id": key, "banco": digest(dump), "tabelas": tables, "arquivos": files}
            (folder / "manifesto.json").write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
            folder.rename(ROOT / key)
        return key
