import json
import re
import tempfile
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from psycopg import sql

from .backup import ROOT, connect, copy_media, digest, inventory, pg


def restore(source, database, destination):
    dump = source / "banco.dump"
    manifest = source / "manifesto.json"
    for item in (dump, manifest):
        if item.is_symlink() or not item.is_file():
            raise CommandError("Cópia incompleta ou inválida.")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if data["id"] != source.name or digest(dump) != data["banco"]:
        raise CommandError("Falha na integridade do banco.")
    files = copy_media(source / "media", destination / "media")
    if files != data["arquivos"]:
        raise CommandError("Falha na integridade dos arquivos.")
    pg("pg_restore", database, "--dbname", database, "--single-transaction",
       "--exit-on-error", "--no-owner", "--no-privileges", dump)
    with connect(database) as conn:
        tables = inventory(conn, files)
        if tables != data["tabelas"]:
            raise CommandError("Os registros restaurados divergem da cópia.")
        # A comparação inclui as sessões. Revogá-las antes de disponibilizar a cópia.
        conn.execute("DELETE FROM public.django_session")
        conn.execute("UPDATE public.core_presentation SET active = false WHERE active")
    rows = sum(table["linhas"] for table in tables.values())
    pdfs = sum(name.lower().endswith(".pdf") for name in files)
    images = sum(name.lower().endswith((".jpg", ".jpeg", ".png", ".webp")) for name in files)
    return (
        f"Integridade confirmada por SHA-256. Tabelas = {len(tables)}, linhas = {rows}, "
        f"arquivos = {len(files)}, imagens = {images}, PDFs = {pdfs}. "
        "Referências de mídia conferidas. Sessões e apresentações revogadas na cópia."
    )


class Command(BaseCommand):
    help = "Restaura uma cópia confiável em banco novo e pasta nova."

    def add_arguments(self, parser):
        parser.add_argument("identificador")
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument("--banco", help="Nome inédito, como recuperacao_01.")
        mode.add_argument("--prova", action="store_true", help="Valida e descarta a restauração.")

    def handle(self, *args, **options):
        key = options["identificador"]
        test = options["prova"]
        source = ROOT / key
        if not re.fullmatch(r"[0-9]{8}T[0-9]{12}Z", key) or source.is_symlink() or not source.is_dir():
            raise CommandError("ID de cópia inválido ou inexistente.")
        database = "prova_" + uuid4().hex if test else options["banco"]
        if not test and not re.fullmatch(r"recuperacao_[a-z0-9_]{1,45}", database):
            raise CommandError("Informe um nome novo no formato recuperacao_01.")
        if database == settings.DATABASES["default"]["NAME"]:
            raise CommandError("Destino ativo proibido.")
        destination = ROOT / database
        if destination.exists() or destination.is_symlink():
            raise CommandError("Pasta de destino já existe.")
        identifier = sql.Identifier(database)
        with tempfile.TemporaryDirectory(dir="/tmp" if test else ROOT, prefix=".restaurar-") as work:
            with connect("postgres", autocommit=True) as admin:
                # Se o banco existir, CREATE falha antes de entrar no bloco de limpeza.
                admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(identifier))
                keep = False
                try:
                    summary = restore(source, database, Path(work))
                    if not test:
                        Path(work).rename(destination)
                        keep = True
                finally:
                    if not keep:
                        admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))
        result = "Banco e mídia temporários removidos." if test else f"Banco {database}, mídia {destination}/media."
        return f"Cópia {key}. {summary} {result}"
