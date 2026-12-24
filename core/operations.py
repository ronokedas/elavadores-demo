"""Agenda, chamados e visitas de campo. Toda mutação usa a empresa da sessão."""
import base64
import binascii
from datetime import date
from io import BytesIO
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Case, IntegerField, OuterRef, Q, Subquery, When
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_http_methods
from PIL import Image, ImageOps

from .access import audit, office_required
from .models import (
    Alert, Building, Document, Issue, Lift, Order, Photo, Preventive, Quote, Ticket, User,
)


def scoped(request, model):
    return model.objects.filter(company=request.company, active=True)


def visible(request, model):
    rows = scoped(request, model)
    if request.user.role == "tech":
        rows = rows.filter(Q(technician=request.user) | Q(technician=None))
    return rows


def technicians(request):
    return User.objects.filter(company=request.company, role="tech", is_active=True).order_by("first_name", "username")


def identifier(raw):
    if not raw or not raw.isascii() or not raw.isdigit() or len(raw) > 18:
        raise Http404
    return int(raw)


def selected_technician(request):
    raw = request.POST.get("technician")
    return get_object_or_404(technicians(request), pk=identifier(raw)) if raw else None


def choices(model, field):
    return model._meta.get_field(field).choices


def filter_context(request, model, rows):
    tech = request.user.role == "tech"
    building_key = "lift__building" if model == Preventive else "building"
    buildings = scoped(request, Building)
    if tech:
        buildings = buildings.filter(pk__in=rows.values(building_key))
    if value := request.GET.get("building"):
        rows = rows.filter(**{building_key: identifier(value)})
    if value := request.GET.get("technician"):
        rows = rows.filter(technician=None if value == "none" else identifier(value))
    status = request.GET.get("status")
    if model == Order and status == "open":
        rows = rows.filter(status__in=["working", "signature", "open"])
    elif status:
        rows = rows.filter(status=status)
    return rows, {
        "buildings": buildings.order_by("name"),
        "technicians": [] if tech else technicians(request),
        "statuses": choices(model, "status"),
    }


@require_http_methods(["GET", "POST"])
def preventive_list(request):
    if request.method == "POST":
        if request.user.role == "tech":
            raise PermissionDenied
        from .routines import generate
        generate(request.company)
        messages.success(request, "Agenda do mês atualizada com os contratos ativos.")
        return redirect("preventive_list")
    rows, context = filter_context(request, Preventive, visible(request, Preventive))
    month = request.GET.get("month", "" if request.GET.get("status") == "late" else timezone.localdate().strftime("%Y-%m"))
    if month:
        try:
            rows = rows.filter(month=date.fromisoformat(month + "-01"))
        except ValueError:
            raise Http404
    orders = visible(request, Order).filter(preventive_id=OuterRef("pk")).exclude(status="canceled")
    if request.GET.get("pk"):
        rows = rows.filter(pk=identifier(request.GET["pk"]))
    context.update(
        month=month,
        rows=rows.select_related("lift__building", "technician").annotate(
            linked=Subquery(orders.values("pk")[:1])
        ).order_by("scheduled", "lift__building__name", "lift__code"),
    )
    return render(request, "ops/preventives.html", context)


def save_assignment(request, preventive, order, technician):
    if order:
        order.technician = technician
        order.save(update_fields=["technician"])
        audit(request, order, "Atribuição de técnico")
    if preventive:
        preventive.technician = technician
        preventive.save(update_fields=["technician"])
        audit(request, preventive, "Atribuição de técnico")


@require_POST
@transaction.atomic
def preventive_action(request, pk):
    preventive = get_object_or_404(visible(request, Preventive).select_for_update(), pk=pk)
    order = scoped(request, Order).select_for_update().filter(preventive=preventive).exclude(status="canceled").first()
    if preventive.status in ("done", "canceled"):
        return redirect("preventive_list")
    action = request.POST.get("action")
    if action == "assign":
        if request.user.role == "tech":
            raise PermissionDenied
        save_assignment(request, preventive, order, selected_technician(request))
        messages.success(request, "Responsável atualizado.")
        return redirect("preventive_list")
    if action != "open":
        raise Http404
    tech = request.user.role == "tech"
    if tech and order and order.technician_id not in (None, request.user.pk):
        raise Http404
    if not order:
        order = Order.objects.create(
            company=request.company, kind="preventive", preventive=preventive,
            lift=preventive.lift, building=preventive.lift.building,
            description="Manutenção preventiva de " + preventive.month.strftime("%m/%Y"),
            technician=preventive.technician,
        )
        audit(request, order, "Abertura pela preventiva")
    if tech:
        start_visit(request, order, preventive)
        return redirect("visit", pk=order.pk)
    return redirect("order_detail", pk=order.pk)


class TicketForm(forms.ModelForm):
    class Meta:
        model = Ticket
        fields = ["building", "lift", "origin", "priority", "description"]
        labels = {
            "building": "Condomínio", "lift": "Elevador (opcional)", "origin": "Origem",
            "priority": "Prioridade", "description": "O que aconteceu?",
        }
        widgets = {"description": forms.Textarea(attrs={"rows": 4, "maxlength": 2000})}

    origin = forms.ChoiceField(label="Origem", choices=[(v, v) for v in ("Ligação", "WhatsApp", "Síndico", "Interno")])

    def __init__(self, request):
        super().__init__(request.POST if request.method == "POST" else None)
        self.fields["building"].queryset = scoped(request, Building).order_by("name")
        self.fields["lift"].queryset = scoped(request, Lift).filter(building__active=True).select_related("building")
        self.fields["lift"].required = False
        self.fields["lift"].empty_label = "A identificar"
        self.fields["description"].required = True

    def clean(self):
        data = super().clean()
        if data.get("lift") and data["lift"].building != data.get("building"):
            self.add_error("lift", "Escolha um elevador do condomínio informado.")
        return data


@office_required
@require_http_methods(["GET", "POST"])
def ticket_create(request):
    form = TicketForm(request)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            ticket = form.save(commit=False)
            ticket.company = request.company
            ticket.opened_by = request.user
            ticket.save()
            audit(request, ticket, "Abertura de chamado")
        messages.success(request, "Chamado registrado na fila de atendimento.")
        return redirect("ticket_list")
    mapping = dict(form.fields["lift"].queryset.values_list("pk", "building_id"))
    return render(request, "ops/ticket_form.html", {"form": form, "mapping": mapping})


@office_required
def ticket_list(request):
    tickets = scoped(request, Ticket)
    status = request.GET.get("status", "open")
    if status == "open":
        tickets = tickets.filter(status__in=["open", "service"])
    elif status:
        tickets = tickets.filter(status=status)
    if priority := request.GET.get("priority"):
        tickets = tickets.filter(priority=priority)
    orders = scoped(request, Order).filter(ticket_id=OuterRef("pk")).exclude(status="canceled")
    tickets = tickets.select_related("building", "lift", "opened_by").annotate(
        linked=Subquery(orders.values("pk")[:1]),
        urgency=Case(When(status__in=["resolved", "canceled"], then=3),
                     When(priority="emergency", then=0), When(priority="high", then=1),
                     default=2, output_field=IntegerField()),
    ).order_by("urgency", "created_at")
    lifts = {}
    for lift in scoped(request, Lift).filter(building__active=True).order_by("code"):
        lifts.setdefault(lift.building_id, []).append(lift)
    for ticket in tickets:
        ticket.options = lifts.get(ticket.building_id, ())
    return render(request, "ops/tickets.html", {
        "tickets": tickets, "technicians": technicians(request), "status": status,
        "priorities": choices(Ticket, "priority"),
    })


@office_required
@require_POST
@transaction.atomic
def ticket_action(request, pk):
    ticket = get_object_or_404(scoped(request, Ticket).select_for_update(), pk=pk)
    if ticket.status not in ("open", "service"):
        return redirect("ticket_list")
    order = scoped(request, Order).filter(ticket=ticket).exclude(status="canceled").first()
    action = request.POST.get("action")
    if action == "open":
        if not order:
            if not ticket.lift_id:
                ticket.lift = get_object_or_404(
                    scoped(request, Lift), building=ticket.building, pk=identifier(request.POST.get("lift"))
                )
            order = Order.objects.create(
                company=request.company, ticket=ticket, building=ticket.building, lift=ticket.lift,
                technician=selected_technician(request), description=ticket.description,
                kind="emergency" if ticket.priority == "emergency" else "corrective",
            )
            ticket.status = "service"
            ticket.save()
            audit(request, order, "Abertura por chamado")
            audit(request, ticket, "Em atendimento")
        return redirect("order_detail", pk=order.pk)
    if action not in ("resolved", "canceled"):
        raise Http404
    reason = request.POST.get("reason", "").strip()
    if order and order.status != "done":
        messages.error(request, "Conclua a ordem vinculada antes de encerrar o chamado.")
    elif not reason or len(reason) > 500:
        messages.error(request, "Informe o motivo do encerramento em até 500 caracteres.")
    else:
        ticket.status, ticket.reason, ticket.resolved_at = action, reason, timezone.now()
        ticket.save()
        audit(request, ticket, "Encerramento de chamado")
        messages.success(request, "Chamado encerrado.")
    return redirect("ticket_list")


def order_list(request):
    rows, context = filter_context(request, Order, visible(request, Order))
    if kind := request.GET.get("kind"):
        rows = rows.filter(kind=kind)
    context.update(
        rows=rows.select_related("building", "lift", "technician", "ticket").annotate(
            urgency=Case(When(status__in=["done", "canceled"], then=3),
                         When(kind="emergency", then=0), When(ticket__priority="high", then=1),
                         default=2, output_field=IntegerField())
        ).order_by("urgency", "-number"),
        kinds=choices(Order, "kind"),
    )
    return render(request, "ops/orders.html", context)


@office_required
@require_http_methods(["GET", "POST"])
def order_create(request):
    lifts = scoped(request, Lift).filter(building__active=True).select_related("building").order_by("building__name", "code")
    kinds = [(code, label) for code, label in choices(Order, "kind") if code in ("inspection", "corrective", "emergency")]
    if request.method == "POST":
        lift = get_object_or_404(lifts, pk=identifier(request.POST.get("lift")))
        kind = request.POST.get("kind")
        description = request.POST.get("description", "").strip()
        if kind in dict(kinds) and description:
            with transaction.atomic():
                order = Order.objects.create(
                    company=request.company, building=lift.building, lift=lift, kind=kind,
                    technician=selected_technician(request), description=description,
                )
                audit(request, order, "Abertura de ordem")
            return redirect("order_detail", pk=order.pk)
        messages.error(request, "Informe o tipo de serviço e a descrição.")
    return render(request, "ops/order_form.html", {
        "lifts": lifts, "kinds": kinds, "technicians": technicians(request),
    })


def locked_order(request, pk):
    # Manter a mesma ordem de bloqueio que a abertura pela preventiva.
    rows = visible(request, Order)
    preventive_id = get_object_or_404(rows.only("preventive_id"), pk=pk).preventive_id
    preventive = None
    if preventive_id:
        preventive = get_object_or_404(visible(request, Preventive).select_for_update(), pk=preventive_id)
    return get_object_or_404(rows.select_for_update(), pk=pk), preventive


def start_visit(request, order, preventive):
    if request.user.role == "tech" and not order.technician_id:
        save_assignment(request, preventive, order, request.user)
    if order.status != "open":
        return
    order.status = "working"
    order.started_at = timezone.now()
    order.checklist = [{"item": item, "result": "", "notes": ""} for item in request.company.checklist]
    order.save()
    audit(request, order, "Início de visita")
    if preventive and preventive.status == "scheduled":
        preventive.status = "route"
        preventive.save(update_fields=["status"])
        audit(request, preventive, "Em rota")


@require_http_methods(["GET", "POST"])
def order_detail(request, pk):
    if request.method == "POST":
        with transaction.atomic():
            order, preventive = locked_order(request, pk)
            if order.status in ("done", "canceled"):
                return redirect("order_detail", pk=pk)
            action = request.POST.get("action")
            if action == "assign" and request.user.role != "tech":
                save_assignment(request, preventive, order, selected_technician(request))
                messages.success(request, "Responsável atualizado.")
                return redirect("order_detail", pk=pk)
            if action != "start":
                raise PermissionDenied
            if not order.technician_id and request.user.role != "tech":
                messages.error(request, "Atribua um técnico para iniciar a visita.")
                return redirect("order_detail", pk=pk)
            start_visit(request, order, preventive)
        return redirect("visit", pk=pk)
    order = get_object_or_404(visible(request, Order), pk=pk)
    return render(request, "ops/detail.html", {
        "order": order, "issues": scoped(request, Issue).filter(order=order),
        "photos": scoped(request, Photo).filter(order=order),
        "technicians": [] if request.user.role == "tech" else technicians(request),
        "reports": Document.objects.filter(company=request.company, order=order, kind="report").order_by("-number"),
    })


def field(data, key, limit=2000):
    value = data.get(key, "").strip()
    if len(value) > limit or "\x00" in value:
        raise ValidationError("Revise o tamanho e os caracteres dos campos preenchidos.")
    return value


def signature_image(raw):
    if not raw:
        return ""
    try:
        header, encoded = raw.split(",", 1)
        if header != "data:image/png;base64" or len(encoded) > 400000:
            raise ValueError
        with Image.open(BytesIO(base64.b64decode(encoded, validate=True)), formats=["PNG"]) as image:
            if image.width > 1600 or image.height > 800:
                raise ValueError
            ink = image.convert("RGBA")
            canvas = Image.new("RGB", ink.size, "white")
            canvas.paste(ink, mask=ink.getchannel("A"))
            if canvas.convert("L").getextrema()[0] > 210:
                raise ValueError
            canvas.thumbnail((900, 400))
            buf = BytesIO()
            canvas.save(buf, format="PNG")
            return header + "," + base64.b64encode(buf.getvalue()).decode("ascii")
    except (binascii.Error, ValueError, OSError, Image.DecompressionBombError, SyntaxError):
        raise ValidationError("Assinatura inválida. Limpe o quadro e assine novamente.")


def photo_image(upload):
    if upload.size > 8 * 1024 * 1024:
        raise ValidationError("A foto ultrapassa 8 MB. Selecione uma imagem menor.")
    try:
        with Image.open(upload, formats=["JPEG", "PNG", "WEBP"]) as photo:
            if photo.width * photo.height > 24000000:
                raise ValueError
            photo.thumbnail((1600, 1600))
            image = ImageOps.exif_transpose(photo).convert("RGB")
            image.info.clear()
            output = BytesIO()
            image.save(output, "JPEG", quality=82)
            return ContentFile(output.getvalue(), name=f"{uuid4().hex}.jpg")
    except (OSError, ValueError, Image.DecompressionBombError, SyntaxError):
        raise ValidationError("Selecione uma foto válida em JPEG, PNG ou WebP com até 24 megapixels.")


def review_checklist(request, order):
    checklist = []
    for index, item in enumerate(order.checklist):
        result = request.POST.get(f"result_{index}")
        notes = field(request.POST, f"notes_{index}", 500)
        if result not in ("ok", "fail", "na"):
            raise ValidationError(f"Marque o resultado de {item['item']}.")
        if result == "fail" and not notes:
            raise ValidationError(f"Descreva a falha em {item['item']}.")
        checklist.append({"item": item["item"], "result": result, "notes": notes if result == "fail" else ""})
    if not checklist:
        raise ValidationError("Cadastre pelo menos um item de checklist nas configurações.")
    order.checklist = checklist
    order.situation = request.POST.get("situation")
    if order.situation not in ("restricted", "released", "stopped"):
        raise ValidationError("Informe a situação final do equipamento.")
    order.notes = field(request.POST, "notes")
    order.next_action = field(request.POST, "next_action", 500)
    if order.situation != "released" and not order.next_action:
        raise ValidationError("Informe a próxima ação para o equipamento parado ou com restrição.")
    uploads = request.FILES.getlist("photo")
    if len(uploads) > 3:
        raise ValidationError("Selecione até três fotos por envio.")
    failures = {row["item"]: row["notes"] for row in checklist if row["result"] == "fail"}
    if failures and not uploads and request.POST.get("without_photo") != "1":
        if not scoped(request, Photo).filter(order=order).exists():
            raise ValidationError("Confirme que deseja registrar a pendência sem foto.")
    existing = scoped(request, Issue).select_for_update().filter(order=order)
    for issue in existing:
        if failures.get(issue.item) == issue.description:
            failures.pop(issue.item)
        elif issue.status != "open" or scoped(request, Quote).filter(issue=issue).exists():
            raise ValidationError("A falha já tem andamento comercial e não pode ser alterada.")
        elif issue.item in failures:
            issue.description = failures.pop(issue.item)
            issue.save(update_fields=["description"])
            audit(request, issue, "Correção da pendência")
        else:
            issue.active = False
            issue.save(update_fields=["active"])
            audit(request, issue, "Remoção por correção")
    for item, description in failures.items():
        issue = Issue.objects.create(
            company=request.company, order=order, lift=order.lift, description=description, item=item,
            severity="Alta" if order.situation == "stopped" else "Normal",
        )
        audit(request, issue, "Pendência de visita")
    photos = [photo_image(upload) for upload in uploads]
    for image in photos:
        photo = Photo.objects.create(company=request.company, order=order, image=image)
        audit(request, photo, "Foto de visita")


def finish_links(request, order, preventive):
    if preventive:
        preventive.status = "done"
        preventive.save(update_fields=["status"])
        scoped(request, Alert).filter(preventive=preventive, kind="late").update(status="resolved")
        audit(request, preventive, "Preventiva feita")
    if order.ticket_id:
        ticket = get_object_or_404(scoped(request, Ticket).select_for_update(), pk=order.ticket_id)
        ticket.status = "resolved"
        ticket.resolved_at = order.finished_at
        ticket.reason = order.notes[:500] or f"Atendimento concluído na OS {order.number}. {order.get_situation_display()}."
        ticket.save()
        audit(request, ticket, "Resolvido pela visita")
    if order.kind == "execution":
        quotes = scoped(request, Quote).filter(execution_order=order, status="approved")
        for issue in scoped(request, Issue).select_for_update().filter(pk__in=quotes.values("issue_id")):
            issue.status = "executed"
            issue.save(update_fields=["status"])
            audit(request, issue, "Reparo executado")


@transaction.atomic
def save_visit(request, pk):
    from .commercial import make_report

    order, preventive = locked_order(request, pk)
    correction = request.POST.get("mode") == "correct"
    resume = request.POST.get("mode") == "sign"
    if correction and request.user.role == "tech":
        raise PermissionDenied
    if order.status == "done" and not correction:
        return "Visita já concluída."
    if order.status == "signature" and not resume:
        return "Visita salva. Falta a assinatura de recebimento."
    if not order.technician_id or order.status == "canceled":
        raise PermissionDenied
    if correction:
        report = scoped(request, Document).filter(order=order, kind="report").first()
        if order.status != "done" or request.POST.get("revision") != str(report.pk if report else 0):
            raise ValidationError("Esta ordem foi alterada. Reabra a ordem antes de corrigir.")
        if not field(request.POST, "reason", 300):
            raise ValidationError("Informe o motivo da correção.")
        if report:
            report.active = False
            report.save(update_fields=["active"])
    elif resume:
        if order.status != "signature":
            raise PermissionDenied
    elif order.status != "working":
        raise PermissionDenied

    if not correction:
        order.signature = signature_image(request.POST.get("signature"))
        order.receiver = field(request.POST, "receiver", 120) if order.signature else ""
        if order.signature and not order.receiver:
            raise ValidationError("Identifique quem assinou o recebimento.")
        if not order.signature:
            if resume:
                raise ValidationError("Colete a assinatura de recebimento.")
            order.absence = field(request.POST, "absence", 300)
            if not order.absence:
                raise ValidationError("Informe o motivo da ausência de assinatura.")
    if not resume:
        review_checklist(request, order)
    if not correction and request.company.signature_required and not order.signature:
        order.status = "signature"
        order.save()
        audit(request, order, "Aguarda assinatura")
        return "Visita salva. Falta a assinatura para concluir e emitir o relatório."

    if not correction:
        order.finished_at = timezone.now()
        order.status = "done"
        finish_links(request, order, preventive)
    order.save()
    audit(request, order, "Correção: " + request.POST["reason"].strip() if correction else "Visita concluída")
    report = make_report(order, request.user)
    if not report.file:
        return "Visita salva. Abra o relatório para tentar gerar o PDF novamente."
    return "Correção registrada e relatório atualizado." if correction else "Visita concluída. Relatório disponível."


@require_http_methods(["GET", "POST"])
def visit(request, pk):
    if request.method == "POST":
        ajax = request.headers.get("Accept") == "application/json"
        try:
            result = save_visit(request, pk)
        except ValidationError as exc:
            if ajax:
                return JsonResponse({"error": exc.messages[0]}, status=422)
            messages.error(request, exc.messages[0])
            return redirect("visit", pk=pk)
        messages.success(request, result)
        if ajax:
            return JsonResponse({"url": reverse("order_detail", args=[pk])})
        return redirect("order_detail", pk=pk)
    order = get_object_or_404(visible(request, Order), pk=pk)
    if order.status == "done" and request.user.role == "tech":
        raise PermissionDenied
    if order.status in ("open", "canceled") or not order.technician_id:
        return redirect("order_detail", pk=pk)
    report = scoped(request, Document).filter(order=order, kind="report").first()
    return render(request, "ops/visit.html", {
        "order": order, "mode": {"signature": "sign", "done": "correct"}.get(order.status, "visit"),
        "revision": report.pk if report else 0,
        "has_photo": scoped(request, Photo).filter(order=order).exists(),
        "situations": choices(Order, "situation"),
    })


urlpatterns = [
    path("preventivas/", preventive_list, name="preventive_list"),
    path("preventivas/<int:pk>/acao/", preventive_action, name="preventive_action"),
    path("chamados/", ticket_list, name="ticket_list"),
    path("chamados/novo/", ticket_create, name="ticket_create"),
    path("chamados/<int:pk>/acao/", ticket_action, name="ticket_action"),
    path("ordens/", order_list, name="order_list"),
    path("ordens/nova/", order_create, name="order_create"),
    path("ordens/<int:pk>/", order_detail, name="order_detail"),
    path("ordens/<int:pk>/visita/", visit, name="visit"),
]
