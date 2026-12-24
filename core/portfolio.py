"""Carteira e administração. Todas as escolhas de objetos vêm da empresa da sessão."""
import csv
import io
import json
import re
import tempfile
import unicodedata
import uuid
import zipfile
from datetime import timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST
from PIL import Image

from .access import audit, office_required, owner_required
from .models import (
    Alert, Audit, Building, Company, Contract, Document, Issue, Lift, Order, Photo,
    Preventive, Quote, Ticket, User,
)
from .routines import generate


def active(request, model):
    return model.objects.filter(company=request.company, active=True)


class BuildingForm(forms.ModelForm):
    class Meta:
        model = Building
        labels = {
            "name": "Condomínio", "address": "Endereço", "district": "Bairro",
            "city": "Cidade", "manager": "Síndico", "manager_phone": "Telefone do síndico",
            "manager_email": "E-mail do síndico", "caretaker": "Zelador",
            "caretaker_phone": "Telefone do zelador", "notes": "Observações",
        }
        fields = tuple(labels)
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}


class BuildingChildForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["building"]
        field.queryset = Building.objects.filter(
            company=self.instance.company, active=True
        ).order_by("name")
        # Mudar o condomínio quebraria os vínculos do histórico.
        field.disabled = bool(self.instance.pk)


class LiftForm(BuildingChildForm):
    class Meta:
        model = Lift
        labels = {
            "building": "Condomínio", "code": "Identificação", "kind": "Tipo",
            "manufacturer": "Fabricante", "model": "Modelo", "capacity": "Capacidade (kg)",
            "stops": "Paradas", "year": "Ano", "serial": "Número de série", "notes": "Observações",
        }
        fields = tuple(labels)
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3}),
            "kind": forms.TextInput(attrs={"placeholder": "Social, serviço, carga ou plataforma"}),
        }

    def clean(self):
        values = super().clean()
        if building := values.get("building"):
            if Lift.objects.filter(company=self.instance.company, building=building, active=True,
                                   code__iexact=values.get("code")).exclude(pk=self.instance.pk).exists():
                self.add_error("code", "Já existe um elevador com essa identificação no condomínio.")
        for key in ("capacity", "stops"):
            if values.get(key) is not None and values[key] < 1:
                self.add_error(key, "Informe um número positivo.")
        if values.get("year") is not None and not 1800 <= values["year"] <= 9999:
            self.add_error("year", "Informe o ano com quatro dígitos.")
        return values


class ContractForm(BuildingChildForm):
    class Meta:
        model = Contract
        labels = {
            "building": "Condomínio", "status": "Situação", "start": "Início", "end": "Fim",
            "amount": "Valor mensal (R$)", "due_day": "Dia do vencimento",
            "adjustment_index": "Índice de reajuste", "next_adjustment": "Próximo reajuste",
            "interval": "Preventiva a cada (meses)", "notes": "Observações",
        }
        fields = tuple(labels)
        widgets = {
            key: forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
            for key in ("start", "end", "next_adjustment")
        }
        widgets["notes"] = forms.Textarea(attrs={"rows": 3})

    def clean(self):
        values = super().clean()
        if values.get("start") and values.get("end") and values["end"] < values["start"]:
            self.add_error("end", "A data final deve ser igual ou posterior ao início.")
        if values.get("due_day") is not None and not 1 <= values["due_day"] <= 31:
            self.add_error("due_day", "Escolha um dia entre 1 e 31.")
        if values.get("amount", Decimal(0)) < 0:
            self.add_error("amount", "O valor não pode ser negativo.")
        if values.get("interval", 1) < 1:
            self.add_error("interval", "Informe pelo menos um mês.")
        return values


# slug, nome da lista, título, formulário, campos de busca
SECTIONS = {
    "building": ("condominios", "buildings", "Condomínio", BuildingForm, (
        "name", "address", "city", "district", "manager", "manager_email", "manager_phone",
        "caretaker", "caretaker_phone",
    )),
    "lift": ("elevadores", "lifts", "Elevador", LiftForm, (
        "code", "building__name", "kind", "model", "manufacturer", "serial",
    )),
    "contract": ("contratos", "contracts", "Contrato", ContractForm, (
        "building__name", "adjustment_index", "notes",
    )),
}


@office_required
def listing(request, section):
    _, _, label, form_cls, search_fields = SECTIONS[section]
    rows = active(request, form_cls.Meta.model)
    query = request.GET.get("q", "").strip()[:160]
    if query:
        condition = Q()
        for field in search_fields:
            condition |= Q(**{field + "__icontains": query})
        rows = rows.filter(condition)
    due = section == "contract" and request.GET.get("due") == "60"
    today = timezone.localdate()
    if section == "building":
        rows = rows.annotate(equipment=Count(
            "lift", filter=Q(lift__company=request.company, lift__active=True)
        )).order_by("name", "pk")
    else:
        rows = rows.select_related("building").filter(building__company=request.company)
        if section == "contract":
            if due:
                rows = rows.filter(status="active", end__range=(today, today + timedelta(days=60)))
            rows = rows.order_by("end", "building__name")
        else:
            rows = rows.order_by("building__name", "code")
    return render(request, "portfolio/list.html", {
        "rows": rows, "section": section, "label": label, "query": query, "due": due,
        "today": today, "soon": today + timedelta(days=60),
        "create_url": section + "_new", "list_url": SECTIONS[section][1],
    })


@office_required
def detail(request, section, pk):
    model = SECTIONS[section][3].Meta.model
    obj = get_object_or_404(active(request, model), pk=pk)
    building = obj if section == "building" else get_object_or_404(
        active(request, Building), pk=obj.building_id
    )
    context = {
        "item": obj, "building": building, "section": section,
        "edit_url": section + "_edit", "archive_url": section + "_archive",
        "list_url": SECTIONS[section][1],
        "contracts": active(request, Contract).filter(building=building).order_by("-start"),
        "lifts": active(request, Lift).filter(building=building).order_by("code"),
    }
    if section != "contract":
        orders = active(request, Order).filter(building=building)
        quotes = active(request, Quote).filter(building=building)
        tickets = active(request, Ticket).filter(building=building)
        issues = active(request, Issue).filter(order__building=building, order__company=request.company)
        if section == "lift":
            orders, quotes = orders.filter(lift=obj), quotes.filter(lift=obj)
            issues, tickets = issues.filter(lift=obj), tickets.filter(lift=obj)
            context["lift"] = obj
            context["upcoming"] = active(request, Preventive).filter(
                lift=obj, status__in=["scheduled", "route", "late"]
            ).order_by("scheduled").first()
            emergencies = tickets.filter(
                priority="emergency", status__in=["open", "service"]
            )
            context["emergency"] = emergencies.first()
            context["door_fault"] = emergencies.filter(description__icontains="porta").exists()
        context.update(
            orders=orders.select_related("lift", "technician").order_by("-created_at"),
            tickets=tickets.order_by("-created_at"),
            quotes=quotes.select_related("lift").order_by("-created_at"),
            issues=issues.exclude(status__in=["executed", "refused"]).select_related("order", "lift"),
            documents=Document.objects.filter(company=request.company).filter(
                Q(order__in=orders) | Q(quote__in=quotes)
            ).order_by("-created_at"),
        )
    return render(request, "portfolio/detail.html", context)


@office_required
@transaction.atomic
def edit(request, section, pk=None):
    _, list_url, label, form_cls, _ = SECTIONS[section]
    model = form_cls.Meta.model
    if pk:
        obj = get_object_or_404(active(request, model).select_for_update(), pk=pk)
    else:
        obj = model(company=request.company)
        if section == "contract":
            obj.interval = request.company.interval
    initial = {}
    building_id = request.GET.get("building", "")
    if not pk and section != "building" and building_id.isdecimal() and len(building_id) <= 18:
        initial["building"] = get_object_or_404(active(request, Building), pk=int(building_id))
    form = form_cls(request.POST if request.method == "POST" else None, instance=obj, initial=initial)
    if form.is_valid():
        try:
            with transaction.atomic():
                obj = form.save()
        except IntegrityError:
            form.add_error(None, "Este cadastro já existe. Confira os dados.")
        else:
            audit(request, obj, "editar" if pk else "criar")
            if section in ("lift", "contract"):
                generate(request.company)
            messages.success(request, f"{label} salvo com sucesso.")
            return redirect(section, obj.pk)
    return render(request, "portfolio/form.html", {
        "form": form, "title": ("Editar " if pk else "Novo ") + label.lower(),
        "cancel": list_url, "child": section != "building",
    })


@office_required
@require_POST
@transaction.atomic
def archive(request, section, pk):
    _, list_url, label, form_cls, _ = SECTIONS[section]
    obj = get_object_or_404(active(request, form_cls.Meta.model).select_for_update(), pk=pk)
    blocked = False
    if section == "building":
        blocked = (active(request, Lift).filter(building=obj).exists()
                   or active(request, Contract).filter(building=obj).exists()
                   or active(request, Ticket).filter(building=obj, status__in=["open", "service"]).exists())
    else:
        blocked = active(request, Preventive).filter(
            **{section: obj}, status__in=["scheduled", "route", "late"]
        ).exists()
        if section == "lift":
            blocked = (blocked or active(request, Order).filter(lift=obj).exclude(
                status__in=["done", "canceled"]).exists()
                or active(request, Ticket).filter(lift=obj, status__in=["open", "service"]).exists())
    if blocked:
        messages.error(request, "Resolva os vínculos ativos ou atendimentos pendentes antes de arquivar.")
        return redirect(section, obj.pk)
    obj.active = False
    obj.save(update_fields=["active"])
    audit(request, obj, "arquivar")
    messages.success(request, f"{label} arquivado. O histórico foi preservado.")
    return redirect(list_url)


def can_admin(request):
    return (request.user.role == "owner" and not request.user.guest
            and (not request.company.demo or request.presenter))


class BrandForm(forms.ModelForm):
    logo = forms.FileField(
        label="Logo", required=False, widget=forms.FileInput(attrs={"accept": "image/png,image/jpeg"}),
        help_text="JPG ou PNG de até 3 MB. Use uma imagem com fundo transparente para a barra lateral.",
    )
    remove_logo = forms.BooleanField(required=False, label="Remover logo")
    primary = forms.RegexField(
        regex=r"\A#[0-9A-Fa-f]{6}\Z", label="Cor primária",
        widget=forms.TextInput(attrs={"type": "color"}),
    )
    secondary = forms.RegexField(
        regex=r"\A#[0-9A-Fa-f]{6}\Z", label="Cor secundária",
        widget=forms.TextInput(attrs={"type": "color"}),
    )

    class Meta:
        model = Company
        labels = {
            "name": "Nome fantasia", "legal_name": "Razão social", "document": "CPF ou CNPJ",
            "phone": "Telefone", "email": "E-mail", "address": "Endereço",
            "engineer": "Responsável técnico", "registration": "Registro profissional",
        }
        fields = ("name", "legal_name", "logo", "remove_logo", "primary", "secondary",
                  "document", "phone", "email", "address", "engineer", "registration")

    def clean_logo(self):
        upload = self.files.get("logo")
        if not upload:
            return self.instance.logo
        if upload.size > 3 * 1024 * 1024:
            raise ValidationError("O arquivo excede 3 MB.")
        try:
            with Image.open(upload, formats=["JPEG", "PNG"]) as image:
                if image.width * image.height > 12_000_000:
                    raise ValidationError("Use um logo de até 12 megapixels.")
                image.thumbnail((900, 450))
                output = io.BytesIO()
                image = image.convert("RGBA")
                image.info.clear()
                image.save(output, "PNG")
        except (OSError, Image.DecompressionBombError, ValueError, SyntaxError) as exc:
            raise ValidationError("Escolha uma imagem JPG ou PNG válida.") from exc
        return ContentFile(output.getvalue(), name=f"{uuid.uuid4().hex}.png")

    def clean(self):
        values = super().clean()
        if values.get("remove_logo"):
            values["logo"] = False
        return values


class WorkflowForm(forms.ModelForm):
    checklist = forms.CharField(
        label="Checklist da visita", widget=forms.Textarea(attrs={"rows": 14}),
        help_text="Um item por linha. Mova as linhas para reordenar os itens. As visitas concluídas mantêm a versão usada.",
    )
    alert_days = forms.CharField(label="Antecedência dos alertas (dias)", help_text="Separe os prazos por vírgula, como 60, 30, 15.")
    interval = forms.IntegerField(label="Intervalo entre preventivas (meses)", min_value=1, max_value=120,
                                  help_text="Padrão para novos contratos.")
    quote_validity = forms.IntegerField(label="Validade das propostas (dias)", min_value=1, max_value=3650)

    class Meta:
        model = Company
        fields = ("checklist", "report_text", "signature_required", "interval", "quote_validity", "alert_days")
        labels = {"report_text": "Texto padrão do relatório", "signature_required": "Exigir assinatura para concluir a visita"}
        widgets = {"report_text": forms.Textarea(attrs={"rows": 5})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["checklist"] = "\n".join(self.instance.checklist)
        self.initial["alert_days"] = ", ".join(map(str, self.instance.alert_days))

    def clean_checklist(self):
        lines = [s.strip() for s in self.cleaned_data["checklist"].splitlines() if s.strip()]
        if not 1 <= len(lines) <= 100 or any(len(s) > 150 for s in lines):
            raise ValidationError("Informe de 1 a 100 itens com até 150 caracteres cada.")
        if len({s.casefold() for s in lines}) != len(lines):
            raise ValidationError("Remova os itens repetidos.")
        return lines

    def clean_alert_days(self):
        values = re.split(r"[,;\s]+", self.cleaned_data["alert_days"])
        if len(values) > 20 or any(not re.fullmatch(r"[0-9]{1,4}", n) or int(n) > 3650 for n in values):
            raise ValidationError("Use até 20 prazos entre 0 e 3650 dias.")
        return sorted(set(map(int, values)), reverse=True)


@owner_required
@transaction.atomic
def settings(request):
    if not can_admin(request):
        raise PermissionDenied
    brand = BrandForm(instance=request.company)
    workflow = WorkflowForm(instance=request.company)
    if request.method == "POST":
        company = Company.objects.select_for_update().get(pk=request.company.pk)
        if request.POST.get("section") == "brand":
            form = brand = BrandForm(request.POST, request.FILES, instance=company)
        elif request.POST.get("section") == "workflow":
            form = workflow = WorkflowForm(request.POST, instance=company)
        else:
            raise Http404
        if form.is_valid():
            form.save()
            audit(request, company, "editar")
            if form is workflow:
                generate(company)
            messages.success(request, "Configurações salvas.")
            return redirect("settings")
    return render(request, "portfolio/settings.html", {
        "brand": brand, "workflow": workflow,
        "team": User.objects.filter(company=request.company, host=False, guest=False).order_by("-is_active", "first_name"),
    })


@never_cache
def logo(request):
    logo_file = request.company.logo
    if not logo_file:
        raise Http404
    try:
        return FileResponse(logo_file.open("rb"), content_type="image/png")
    except FileNotFoundError as exc:
        raise Http404 from exc


class MemberForm(forms.ModelForm):
    first_name = forms.CharField(label="Nome", max_length=150)
    email = forms.EmailField(label="E-mail de acesso", max_length=150)
    password_new = forms.CharField(
        label="Nova senha", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        required=False, strip=False, max_length=256,
    )

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "phone", "role", "is_active", "password_new")
        labels = {"last_name": "Sobrenome", "phone": "Telefone", "role": "Perfil", "is_active": "Acesso ativo"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password_new"].required = not self.instance.pk
        if self.instance.pk:
            self.fields["password_new"].help_text = "Deixe em branco para manter a senha."

    def clean_email(self):
        return self.cleaned_data["email"].lower()

    def clean(self):
        values = super().clean()
        if password := values.get("password_new"):
            try:
                validate_password(password, User(email=values.get("email", ""),
                                                  first_name=values.get("first_name", "")))
            except ValidationError as exc:
                self.add_error("password_new", exc)
        return values


@sensitive_post_parameters("password_new")
@owner_required
@transaction.atomic
def member(request, pk=None):
    if not can_admin(request) or request.company.demo:
        raise PermissionDenied
    if pk:
        obj = get_object_or_404(User.objects.select_for_update(), pk=pk, company=request.company,
                                host=False, guest=False, is_superuser=False)
    else:
        obj = User(company=request.company)
    form = MemberForm(request.POST if request.method == "POST" else None, instance=obj)
    if obj.pk == request.user.pk:
        form.fields["is_active"].disabled = form.fields["role"].disabled = True
    if form.is_valid():
        obj.username = obj.email
        if password := form.cleaned_data.get("password_new"):
            obj.set_password(password)
        try:
            with transaction.atomic():
                obj.save()
        except IntegrityError:
            form.add_error("email", "Não foi possível usar esse e-mail de acesso.")
        else:
            audit(request, obj, "editar" if pk else "criar")
            messages.success(request, "Acesso salvo.")
            return redirect("settings")
    return render(request, "portfolio/form.html", {
        "title": "Editar acesso" if pk else "Novo acesso", "form": form, "cancel": "settings",
    })


BUILDING_COLUMNS = {
    "condominio": "name", "endereco": "address", "bairro": "district", "cidade": "city",
    "sindico": "manager", "telefone_sindico": "manager_phone", "email_sindico": "manager_email",
    "zelador": "caretaker", "telefone_zelador": "caretaker_phone", "observacoes": "notes",
}
LIFT_COLUMNS = {
    "elevador": "code", "tipo": "kind", "fabricante": "manufacturer", "modelo": "model",
    "capacidade": "capacity", "paradas": "stops", "ano": "year", "serie": "serial",
    "observacoes_elevador": "notes",
}
COLUMN_NAMES = {
    "nome": "condominio", "nome_condominio": "condominio", "identificacao": "elevador",
    "codigo": "elevador", "numero_de_serie": "serie", "capacidade_kg": "capacidade",
    "sindico_telefone": "telefone_sindico", "sindico_email": "email_sindico",
    "zelador_telefone": "telefone_zelador", "e_mail_sindico": "email_sindico",
}


def column_name(value):
    name = unicodedata.normalize("NFKD", value.lower()).encode("ascii", "ignore").decode()
    name = re.sub(r"[^a-z0-9]+", "_", name).strip("_")
    return COLUMN_NAMES.get(name, name)


def read_rows(upload):
    if not upload:
        raise ValidationError("Selecione a planilha CSV.")
    if upload.size > 2 * 1024 * 1024:
        raise ValidationError("Escolha um arquivo de até 2 MB.")
    raw = upload.read()
    try:
        source = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        source = raw.decode("cp1252")
    if "\x00" in source:
        raise ValidationError("Escolha um arquivo CSV em UTF-8.")
    header = source.partition("\n")[0]
    delimiter = ";" if header.count(";") >= header.count(",") else ","
    reader = csv.reader(io.StringIO(source, newline=""), delimiter=delimiter, strict=True)
    columns = [column_name(name) for name in next(reader, [])]
    if "condominio" not in columns:
        raise ValidationError("Inclua o cabeçalho condominio na primeira linha.")
    if len(set(columns)) < len(columns) or set(columns) - (BUILDING_COLUMNS | LIFT_COLUMNS).keys():
        raise ValidationError("Há colunas repetidas ou desconhecidas. Confira o modelo.")
    rows = []
    for values in reader:
        if any(value.strip() for value in values):
            rows.append((reader.line_num, columns, [v.strip() for v in values]))
        if len(rows) > 2000:
            raise ValidationError("Divida o arquivo em lotes de até 2.000 linhas.")
    if not rows:
        raise ValidationError("Não há linhas de dados neste arquivo.")
    return rows


def save_import(request, form):
    if not form.is_valid():
        raise ValidationError([
            f"{form.fields[key].label if key in form.fields else 'Cadastro'} — {error}"
            for key, errors in form.errors.items() for error in errors
        ])
    obj = form.save()
    audit(request, obj, "importar")
    return obj


@transaction.atomic
def import_row(request, columns, values):
    if len(values) != len(columns):
        raise ValidationError("Quantidade de colunas diferente do cabeçalho.")
    row = dict(zip(columns, values))
    data = {field: row[key] for key, field in BUILDING_COLUMNS.items() if row.get(key)}
    if not data.get("name"):
        raise ValidationError("Informe o nome do condomínio.")
    matches = active(request, Building).filter(name__iexact=data["name"])
    if data.get("address"):
        matches = matches.filter(address__iexact=data["address"])
    matches = list(matches[:2])
    if len(matches) > 1:
        raise ValidationError("Há mais de um condomínio com esse nome. Informe o endereço.")
    if matches:
        building = matches[0]
        if any(getattr(building, key).casefold() != value.casefold() for key, value in data.items()):
            raise ValidationError("Os dados divergem do cadastro do condomínio. Revise os contatos e o endereço.")
    else:
        building = save_import(request, BuildingForm(data, instance=Building(company=request.company)))
    lift_data = {field: row[key] for key, field in LIFT_COLUMNS.items() if row.get(key)}
    if lift_data:
        lift = Lift(company=request.company)
        fields = {"building": building.pk, "capacity": lift.capacity, "stops": lift.stops,
                  "kind": lift.kind, **lift_data}
        save_import(request, LiftForm(fields, instance=lift))
    elif matches:
        raise ValidationError("Condomínio já cadastrado.")
    return int(not matches), int(bool(lift_data))


@owner_required
def import_csv(request):
    if not can_admin(request):
        raise PermissionDenied
    if request.method == "GET" and "modelo" in request.GET:
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="modelo-carteira.csv"'
        response.write("\ufeff")
        writer = csv.writer(response, delimiter=";")
        writer.writerow([*BUILDING_COLUMNS, *LIFT_COLUMNS])
        writer.writerow(["Residencial Exemplo", "Rua das Flores, 20", "Nazaré", "Belém",
                         "Ana", "91000-0000", "ana@example.com", "José", "92000-0000", "",
                         "Social 01", "Social", "Exemplo", "A", 600, 10, 2020, "12345", ""])
        return response
    context = {"columns": [*BUILDING_COLUMNS, *LIFT_COLUMNS]}
    if request.method == "POST":
        try:
            rows = read_rows(request.FILES.get("file"))
        except ValidationError as exc:
            context["error"] = exc.messages[0]
        except (csv.Error, UnicodeError):
            context["error"] = "Não foi possível ler o CSV. Confira a codificação e as aspas do arquivo."
        else:
            errors = []
            buildings = lifts = 0
            with transaction.atomic():
                Company.objects.select_for_update().get(pk=request.company.pk)
                for line, columns, values in rows:
                    try:
                        new_building, new_lift = import_row(request, columns, values)
                    except ValidationError as exc:
                        errors.append((line, " ".join(exc.messages)))
                    except IntegrityError:
                        errors.append((line, "Registro duplicado ou dados incompatíveis."))
                    else:
                        buildings += new_building
                        lifts += new_lift
                if lifts:
                    generate(request.company)
            context.update(errors=errors, imported=len(rows) - len(errors), buildings=buildings,
                           lifts=lifts, has_result=True)
    return render(request, "portfolio/import.html", context)


def csv_value(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        # Impede que texto livre seja interpretado como fórmula por uma planilha.
        return "'" + value
    return value


@never_cache
@owner_required
def export_csv(request):
    if not can_admin(request):
        raise PermissionDenied
    datasets = (
        ("empresa", Company), ("usuarios", User), ("condominios", Building),
        ("elevadores", Lift), ("contratos", Contract), ("preventivas", Preventive),
        ("chamados", Ticket), ("ordens", Order), ("fotos", Photo), ("pendencias", Issue),
        ("propostas", Quote), ("documentos", Document), ("alertas", Alert), ("auditoria", Audit),
    )
    archive_file = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    with zipfile.ZipFile(archive_file, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for filename, model in datasets:
            if model == Company:
                records = Company.objects.filter(pk=request.company.pk)
            else:
                records = model.objects.filter(company=request.company)
            fields = [field.attname for field in model._meta.concrete_fields]
            if model == User:
                fields = ["id", "company_id", "first_name", "last_name", "email", "role",
                          "phone", "is_active", "last_login", "date_joined"]
            with bundle.open(filename + ".csv", "w") as output:
                with io.TextIOWrapper(output, encoding="utf-8-sig", newline="") as stream:
                    writer = csv.writer(stream, delimiter=";")
                    writer.writerow(fields)
                    for row in records.order_by("pk").values_list(*fields).iterator():
                        writer.writerow(csv_value(value) for value in row)
    archive_file.seek(0)
    return FileResponse(archive_file, as_attachment=True, filename="dados-empresa.zip",
                        content_type="application/zip")


urlpatterns = [
    path("configuracoes/", settings, name="settings"),
    path("configuracoes/logo/", logo, name="logo"),
    path("configuracoes/equipe/novo/", member, name="team_new"),
    path("configuracoes/equipe/<int:pk>/", member, name="team_user"),
    path("configuracoes/importar/", import_csv, name="import_csv"),
    path("configuracoes/exportar/", export_csv, name="export_csv"),
]
for section, (slug, plural, *_) in SECTIONS.items():
    options = {"section": section}
    urlpatterns += [
        path(f"{slug}/", listing, options, name=plural),
        path(f"{slug}/novo/", edit, options, name=section + "_new"),
        path(f"{slug}/<int:pk>/", detail, options, name=section),
        path(f"{slug}/<int:pk>/editar/", edit, options, name=section + "_edit"),
        path(f"{slug}/<int:pk>/arquivar/", archive, options, name=section + "_archive"),
    ]
