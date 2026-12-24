"""Propostas, pendências, alertas e emissão privada dos documentos de serviço."""

import base64
import logging
import re
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import path, reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_safe
from PIL import Image

from .access import audit, office_required
from .models import Alert, Document, Issue, Lift, Order, Preventive, Quote, User

logger = logging.getLogger(__name__)
GET_POST = require_http_methods(["GET", "POST"])


def _money(value):
    return f"R$ {value:,.2f}".translate(str.maketrans(".,", ",."))


def _budget(quote):
    rows = []
    for item in quote.items:
        price = Decimal(str(item["price"]))
        subtotal = price * int(item["quantity"])
        rows.append({**item, "price": _money(price), "subtotal": _money(subtotal)})
    return {
        "rows": rows,
        "parts": _money(quote.total - quote.labor),
        "labor": _money(quote.labor),
        "total": _money(quote.total),
    }


def _png(data):
    if len(data) > 5 * 1024 * 1024:
        raise ValueError("Imagem muito grande.")
    with Image.open(BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
        if image.width * image.height > 12000000:
            raise ValueError("Dimensões inválidas.")
        image.thumbnail((1100, 640))
        output = BytesIO()
        image.convert("RGBA").save(output, format="PNG")
        return output.getvalue()


def _render_pdf(doc, obj):
    from weasyprint import HTML

    company = doc.company
    assets = {}
    if company.logo:
        with company.logo.open("rb") as logo:
            assets["private:logo"] = _png(logo.read(5 * 1024 * 1024 + 1))

    # Only these two in-memory images can be read. No network or filesystem URLs.
    def fetch(url):
        if url not in assets:
            raise ValueError("Recurso não autorizado.")
        return {"string": assets[url], "mime_type": "image/png"}

    def color(value, fallback):
        return value if re.fullmatch("#[0-9a-fA-F]{6}", value or "") else fallback

    context = {
        "company": company, "doc": doc, "source": obj,
        "primary": color(company.primary, "#163459"),
        "secondary": color(company.secondary, "#00A49C"),
    }
    if doc.kind == "quote":
        context.update(quote=obj, **_budget(obj))
    else:
        if obj.signature:
            prefix, _, data = obj.signature.partition(",")
            if prefix != "data:image/png;base64" or len(data) > 4000000:
                raise ValueError("Formato de assinatura inválido.")
            assets["private:signature"] = _png(base64.b64decode(data, validate=True))
        context.update(
            order=obj,
            issues=Issue.objects.filter(company=company, order=obj, active=True).order_by("pk"),
            upcoming=Preventive.objects.filter(
                company=company, lift=obj.lift, active=True, status__in=["scheduled", "route"],
                scheduled__gte=timezone.localdate(obj.finished_at),
            ).exclude(pk=obj.preventive_id).order_by("scheduled").first(),
        )
    html = render_to_string("commercial/pdf.html", context)
    return HTML(string=html, url_fetcher=fetch).write_pdf()


@transaction.atomic
def _issue_document(obj, user, kind):
    if user and (user.company_id != obj.company_id or (kind == "quote" and user.role == "tech")):
        raise PermissionDenied
    obj = type(obj).objects.select_for_update().get(
        pk=obj.pk, active=True, company_id=obj.company_id,
        lift__company_id=obj.company_id, building__company_id=obj.company_id,
    )
    if kind == "report":
        if obj.status != "done" or (user and user.role == "tech" and obj.technician_id != user.pk):
            raise PermissionDenied
        reference = {"order": obj}
    else:
        reference = {"quote": obj}
    doc, _ = Document.objects.get_or_create(
        company=obj.company, kind=kind, active=True, **reference, defaults={"author": user},
    )
    if not doc.file:
        try:
            pdf = _render_pdf(doc, obj)
            doc.file.save(f"{kind}-{doc.number}.pdf", ContentFile(pdf), save=False)
        except Exception as error:
            # Keep the reserved number and source even if the renderer or storage fails.
            logger.error("Falha de emissão de PDF %s (%s)", doc.pk, type(error).__name__)
            return doc
        doc.save(update_fields=["file"])
    return doc


def make_report(order, user):
    return _issue_document(order, user, "report")


def make_quote(quote, user):
    return _issue_document(quote, user, "quote")


def _order(request, pk):
    orders = Order.objects.filter(company=request.company, active=True, status="done")
    if request.user.role == "tech":
        orders = orders.filter(technician=request.user)
    return get_object_or_404(orders, pk=pk)


def _proposal(request, pk):
    return get_object_or_404(Quote, pk=pk, company=request.company, active=True)


def _download(request, doc):
    name = "relatorio" if doc.kind == "report" else "proposta"
    try:
        stream = doc.file.open("rb")
    except FileNotFoundError as error:
        raise Http404("Arquivo indisponível.") from error
    response = FileResponse(
        stream, content_type="application/pdf", filename=f"{name}-{doc.number:05d}.pdf",
        as_attachment=request.GET.get("baixar") == "1",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _pdf(request, obj, kind):
    if request.method == "POST":
        doc = _issue_document(obj, request.user, kind)
        audit(request, doc, "Repetiu emissão do PDF")
        if doc.file:
            return redirect("report_pdf" if kind == "report" else "quote_pdf", obj.pk)
        messages.error(request, "Não foi possível gerar o arquivo. Seus dados estão salvos.")
    else:
        reference = {"order": obj} if kind == "report" else {"quote": obj}
        doc = Document.objects.filter(
            company=request.company, active=True, kind=kind, **reference,
        ).first()
        if doc and doc.file:
            return _download(request, doc)
    return render(request, "commercial/retry.html", {"obj": obj, "kind": kind})


@GET_POST
def report_pdf(request, pk):
    return _pdf(request, _order(request, pk), "report")


@office_required
@GET_POST
def quote_pdf(request, pk):
    return _pdf(request, _proposal(request, pk), "quote")


@require_safe
def document_pdf(request, pk):
    doc = get_object_or_404(Document, company=request.company, pk=pk)
    if doc.kind == "report" and doc.order_id:
        _order(request, doc.order_id)
    elif doc.kind == "quote" and doc.quote_id and request.user.role in ("office", "owner"):
        _proposal(request, doc.quote_id)
    else:
        raise Http404
    if not doc.file:
        raise Http404
    return _download(request, doc)


def _share(obj, summary, pdf_route):
    digits = re.sub(r"[^0-9]", "", obj.building.manager_phone)
    if len(digits) in (10, 11):
        digits = "55" + digits
    if not 12 <= len(digits) <= 15:
        digits = ""
    return {
        "summary": summary,
        "whatsapp": f"https://wa.me/{digits}?" + urlencode({"text": summary}),
        "has_phone": bool(digits),
        "pdf_url": reverse(pdf_route, args=[obj.pk]),
    }


@require_safe
def report_share(request, pk):
    order = _order(request, pk)
    date = timezone.localdate(order.finished_at or order.created_at)
    summary = (
        f"{request.company.name} • OS {order.number:05d}\n"
        f"{order.building.name} · {order.lift.code}\n"
        f"{order.get_kind_display()} em {date:%d/%m/%Y}. "
        f"Situação final: {order.get_situation_display()}."
    )
    if order.next_action:
        summary += f"\nPróxima ação: {order.next_action}"
    return render(request, "commercial/report.html", {
        "order": order, **_share(order, summary, "report_pdf"),
        "history": Document.objects.filter(
            company=request.company, kind="report", order=order,
        ).exclude(file="").order_by("-number"),
    })

class Price(forms.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(
            min_value=Decimal("0"), max_digits=10, decimal_places=2,
            widget=forms.TextInput(attrs={"inputmode": "decimal", "placeholder": "0,00"}),
            **kwargs,
        )

    def to_python(self, value):
        if isinstance(value, str) and "," in value:
            if not re.fullmatch(r"(?:\d+|\d{1,3}(?:\.\d{3})+),\d{1,2}", value.strip()):
                raise ValidationError("Informe o valor em reais, como 120,50.")
            value = value.replace(".", "").replace(",", ".")
        return super().to_python(value)


class QuoteForm(forms.Form):
    lift = forms.ModelChoiceField(queryset=Lift.objects.none(), label="Condomínio e elevador")
    labor = Price(label="Mão de obra (R$)", initial="0,00")
    deadline = forms.CharField(label="Prazo de execução", max_length=120,
                               widget=forms.TextInput(attrs={"placeholder": "Ex. 5 dias úteis"}))
    valid_until = forms.DateField(label="Validade", widget=forms.DateInput(
        format="%Y-%m-%d", attrs={"type": "date"},
    ))
    terms = forms.CharField(label="Condições comerciais", max_length=3000,
                            widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, company, issue, data):
        super().__init__(data)
        today = timezone.localdate()
        self.fields["valid_until"].initial = today + timedelta(days=company.quote_validity)
        self.fields["valid_until"].widget.attrs["min"] = today.isoformat()
        lift = self.fields["lift"]
        lift.queryset = Lift.objects.filter(
            company=company, active=True, building__active=True, building__company=company,
        ).select_related("building").order_by("building__name", "code")
        lift.label_from_instance = lambda obj: f"{obj.building.name} · {obj.code}"
        if issue:
            lift.initial = issue.lift_id
            lift.disabled = True

    def clean_valid_until(self):
        value = self.cleaned_data["valid_until"]
        if value < timezone.localdate():
            raise ValidationError("A validade não pode ser anterior a hoje.")
        return value


class ItemForm(forms.Form):
    description = forms.CharField(max_length=400, label="Peça ou serviço")
    quantity = forms.IntegerField(min_value=1, max_value=99999, initial=1, label="Qtde.")
    price = Price(label="Unitário (R$)")


Items = forms.formset_factory(
    ItemForm, extra=0, min_num=1, validate_min=True, max_num=50, validate_max=True, absolute_max=50,
)


@office_required
@require_safe
def quotes(request):
    status = request.GET.get("status", "")
    proposals = Quote.objects.filter(company=request.company, active=True).select_related(
        "building", "lift",
    ).order_by("-number")
    if status:
        proposals = proposals.filter(status=status)
    issues = Issue.objects.filter(
        company=request.company, active=True, status="open", order__active=True,
        lift__active=True, lift__building__active=True,
    ).select_related("order", "lift__building").order_by("-created_at")
    return render(request, "commercial/quotes.html", {
        "issues": issues, "proposals": proposals, "status": status,
        "statuses": Quote._meta.get_field("status").choices,
    })


@office_required
@GET_POST
@transaction.atomic
def quote_new(request):
    issue = None
    issue_id = request.GET.get("issue")
    data = request.POST if request.method == "POST" else None
    if issue_id:
        if not re.fullmatch(r"[0-9]{1,18}", issue_id):
            raise Http404
        issues = Issue.objects.filter(
            company=request.company, active=True, lift__company=request.company,
            order__company=request.company, order__active=True,
        )
        if data is not None:
            issues = issues.select_for_update(of=("self",))
        issue = get_object_or_404(issues, pk=issue_id)
        if issue.status != "open":
            existing = Quote.objects.filter(company=request.company, issue=issue, active=True).last()
            if existing:
                return redirect("quote", existing.pk)
            raise Http404
    form = QuoteForm(request.company, issue, data)
    initial = [{"description": issue.description[:400]}] if issue else None
    items = Items(data, initial=initial, prefix="items")
    if data is not None and form.is_valid() and items.is_valid():
        fields = form.cleaned_data
        lines = [line for line in items.cleaned_data if line]
        parts = sum(line["quantity"] * line["price"] for line in lines)
        total = parts + fields["labor"]
        if total <= 0 or total > Decimal("9999999999.99"):
            form.add_error(None, "O total precisa estar entre R$ 0,01 e R$ 9.999.999.999,99.")
        else:
            obj = Quote.objects.create(
                company=request.company, building=fields["lift"].building, issue=issue,
                items=[{**line, "price": str(line["price"])} for line in lines],
                total=total, status="draft", **fields,
            )
            audit(request, obj, "Criou proposta")
            if issue:
                issue.status = "quoted"
                issue.save(update_fields=["status"])
                audit(request, issue, "Orçou pendência")
            doc = make_quote(obj, request.user)
            if doc.file:
                audit(request, doc, "Emitiu proposta")
                messages.success(request, "Proposta registrada e PDF disponível.")
            else:
                messages.warning(request, "Proposta salva. Abra o PDF para repetir a emissão.")
            return redirect("quote", obj.pk)
    return render(request, "commercial/new.html", {"form": form, "items": items, "issue": issue})


def _technicians(company):
    return User.objects.filter(company=company, role="tech", is_active=True).order_by("first_name")


def _quote_action(request, obj):
    action = request.POST.get("action")
    now = timezone.now()
    if action == "execute" and obj.status == "approved" and not obj.execution_order_id:
        tech_id = request.POST.get("technician")
        technician = None
        if tech_id:
            if not re.fullmatch("[0-9]{1,18}", tech_id):
                raise Http404
            technician = get_object_or_404(_technicians(request.company), pk=tech_id)
        # A ficha do técnico contém exclusivamente o escopo do serviço.
        scope = "\n".join(f'{row["quantity"]} × {row["description"]}' for row in obj.items)
        order = Order.objects.create(
            company=request.company, building=obj.building, lift=obj.lift,
            technician=technician, kind="execution", status="open", description=scope,
        )
        obj.execution_order = order
        obj.save(update_fields=["execution_order"])
        audit(request, order, "Abriu ordem de execução")
        audit(request, obj, "Vinculou ordem de execução")
        messages.success(request, f"Ordem de execução {order.number:05d} criada.")
        return redirect("order_detail", order.pk)
    if obj.valid_until < timezone.localdate() and obj.status in ("draft", "sent"):
        messages.error(request, "O prazo desta proposta terminou.")
    elif action == "send" and obj.status == "draft":
        obj.status = "sent"
        obj.sent_at = now
        obj.save(update_fields=["status", "sent_at"])
        audit(request, obj, "Registrou envio da proposta")
        messages.success(request, "Envio registrado.")
    elif action in ("approve", "refuse") and obj.status == "sent":
        reason = request.POST.get("reason", "").strip()
        if not reason or len(reason) > 1000:
            messages.error(request, "Informe o motivo da decisão em até 1.000 caracteres.")
            return redirect("quote", obj.pk)
        obj.status = "approved" if action == "approve" else "refused"
        obj.decided_at = now
        obj.reason = reason
        obj.save(update_fields=["status", "decided_at", "reason"])
        audit(request, obj, "Registrou decisão da proposta")
        if obj.issue_id:
            issue = get_object_or_404(
                Issue.objects.select_for_update(), pk=obj.issue_id, company=request.company, active=True,
            )
            issue.status = obj.status
            issue.save(update_fields=["status"])
            audit(request, issue, "Registrou decisão sobre reparo")
        Alert.objects.filter(company=request.company, active=True, quote=obj).update(status="resolved")
        messages.success(request, "Decisão registrada.")
    else:
        messages.warning(request, "Esta ação não está disponível no estado atual da proposta.")
    return redirect("quote", obj.pk)


@office_required
@GET_POST
def quote(request, pk):
    if request.method == "POST":
        with transaction.atomic():
            obj = get_object_or_404(
                Quote.objects.select_for_update(), company=request.company, active=True, pk=pk,
            )
            return _quote_action(request, obj)
    obj = _proposal(request, pk)
    summary = (
        f"{request.company.name} • Proposta {obj.number:05d}\n"
        f"{obj.building.name} · {obj.lift.code}\n"
        f"Valor total de {_money(obj.total)}. Validade até {obj.valid_until:%d/%m/%Y}. "
        f"Prazo de execução: {obj.deadline}."
    )
    return render(request, "commercial/detail.html", {
        "quote": obj, **_budget(obj), **_share(obj, summary, "quote_pdf"),
        "technicians": _technicians(request.company), "today": timezone.localdate(),
    })


@office_required
@GET_POST
def alerts(request):
    status = request.GET.get("status", "pending")
    events = Alert.objects.filter(company=request.company, active=True)
    if request.method == "POST":
        with transaction.atomic():
            pk = request.POST.get("pk", "")
            if not re.fullmatch("[0-9]{1,18}", pk):
                raise Http404
            event = get_object_or_404(events.select_for_update(), pk=pk)
            action = request.POST.get("action")
            if action in ("seen", "resolved") and event.status != "resolved":
                event.status = action
                event.save(update_fields=["status"])
                audit(request, event, "Atualizou alerta")
        return redirect(request.get_full_path())
    if status == "pending":
        events = events.exclude(status="resolved")
    elif status:
        events = events.filter(status=status)
    events = events.select_related(
        "contract__building", "quote__building", "preventive__lift__building",
    ).order_by("event_date", "pk")
    today = timezone.localdate()
    for event in events:
        event.remaining = (event.event_date - today).days
    return render(request, "commercial/alerts.html", {
        "events": events, "status": status, "statuses": Alert._meta.get_field("status").choices,
    })


urlpatterns = [
    path("propostas/", quotes, name="quotes"),
    path("propostas/nova/", quote_new, name="quote_new"),
    path("propostas/<int:pk>/", quote, name="quote"),
    path("propostas/<int:pk>/pdf/", quote_pdf, name="quote_pdf"),
    path("relatorios/<int:pk>/pdf/", report_pdf, name="report_pdf"),
    path("relatorios/<int:pk>/compartilhar/", report_share, name="report_share"),
    path("documentos/<int:pk>/", document_pdf, name="document_pdf"),
    path("alertas/", alerts, name="alerts"),
]
