"""Portal do síndico, financeiro demonstrativo, WhatsApp em modo teste e
certificado/plano (Lei PA 7.393/2010). Tudo pensado para a demo comercial:
dados fictícios, Pix/boleto apenas simulados e nenhuma cobrança real.
"""
import csv
import json
import re
import urllib.request
from base64 import b64encode
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

import qrcode
from django.conf import settings
from django.contrib import messages
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import path, reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_safe

from .access import audit, office_required
from .commercial import _download, _money, make_quote, make_report
from .models import (Building, Charge, ClientLink, Contract, Document, Issue,
                     Lift, MessageLog, Order, Preventive, Quote, Ticket, User)

GET_POST = require_http_methods(["GET", "POST"])


def _digits(raw):
    digits = re.sub(r"[^0-9]", "", raw or "")
    if len(digits) in (10, 11):
        digits = "55" + digits
    return digits if 12 <= len(digits) <= 15 else ""


def _mask(digits):
    return ("•••" + digits[-4:]) if digits else ""


def send_whatsapp(company, building, phone, kind, text, opt_in=False):
    """Modo teste: simula por padrão. Envio real só com opt-in explícito,
    WHATSAPP_DEMO_REAL=1 e dentro do limite anti-spam da demonstração."""
    digits = _digits(phone)
    log = MessageLog(company=company, building=building, kind=kind,
                     destination=_mask(digits))
    if not digits:
        log.status, log.detail = "blocked", "Número inválido."
    elif not opt_in:
        log.status = "simulated"
        log.detail = "Automática em modo teste (sem envio real, sem opt-in)."
    elif not settings.WHATSAPP_DEMO_REAL:
        log.status = "simulated"
        log.detail = "Opt-in registrado; envio real desligado nesta instância."
    else:
        hour = MessageLog.objects.filter(
            company=company, status="sent",
            created_at__gte=timezone.now() - timedelta(hours=1)).count()
        day = MessageLog.objects.filter(
            company=company, status="sent",
            created_at__gte=timezone.now() - timedelta(days=1)).count()
        if hour >= 3 or day >= 20:
            log.status, log.detail = "blocked", "Limite anti-spam da demo atingido."
        else:
            try:
                req = urllib.request.Request(
                    settings.WHATSAPP_API_URL,
                    data=json.dumps({"number": digits, "message": text}).encode(),
                    headers={"Content-Type": "application/json",
                             "User-Agent": "VerticeElevadoresDemo/1.0"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    ok = 200 <= resp.status < 300
                log.status = "sent" if ok else "failed"
                log.detail = f"whatsapp-webjs-api HTTP {resp.status} (teste, opt-in)."
            except Exception as error:  # nunca derruba o fluxo da demo
                log.status, log.detail = "failed", f"Falha no envio de teste: {type(error).__name__}."
    log.save()
    return log


def _qr(url):
    png = BytesIO()
    qrcode.make(url, box_size=6).save(png, format="PNG")
    return "data:image/png;base64," + b64encode(png.getvalue()).decode("ascii")


def get_client_link(request, building):
    link = ClientLink.objects.filter(
        company=building.company, building=building, active=True,
        expires__gt=timezone.now()).order_by("-pk").first()
    if not link:
        room = getattr(request, "room", None) if getattr(request, "is_demo", False) else None
        link = ClientLink.objects.create(
            company=building.company, building=building,
            presentation=room, expires=timezone.now() + timedelta(days=30))
    return link


def portal_url(request, link):
    return request.build_absolute_uri(reverse("client_portal", args=[link.token]))


# ---------------------------------------------------------------- PDFs PA
def _issue_pdf(company, kind, context, reference):
    doc, _ = Document.objects.get_or_create(
        company=company, kind=kind, active=True, defaults={}, **reference)
    if not doc.file:
        from weasyprint import HTML
        html = render_to_string("extras/pdf.html", {
            "company": company, "doc": doc, "kind": kind, **context})
        pdf = HTML(string=html, url_fetcher=lambda url: (_ for _ in ()).throw(
            ValueError("Recurso não autorizado."))).write_pdf()
        doc.file.save(f"{kind}-{doc.number}.pdf", ContentFile(pdf), save=False)
        doc.save(update_fields=["file"])
    return doc


def certificate_doc(order):
    upcoming = Preventive.objects.filter(
        company=order.company, lift=order.lift, active=True,
        status__in=["scheduled", "route"]).order_by("scheduled").first()
    return _issue_pdf(order.company, "certificate",
                      {"order": order, "upcoming": upcoming},
                      {"order": order, "building": order.building, "lift": order.lift})


def plan_doc(building):
    lifts = Lift.objects.filter(company=building.company, building=building, active=True)
    contract = Contract.objects.filter(
        company=building.company, building=building, active=True,
        status="active").order_by("end").first()
    upcoming = Preventive.objects.filter(
        company=building.company, lift__building=building, active=True,
        status__in=["scheduled", "route", "late"]).select_related("lift").order_by("scheduled")[:12]
    return _issue_pdf(building.company, "plan",
                      {"building": building, "lifts": lifts, "contract": contract,
                       "upcoming": upcoming, "checklist": building.company.checklist},
                      {"building": building})


@require_safe
def certificate_pdf(request, pk):
    orders = Order.objects.filter(company=request.company, active=True, status="done")
    if request.user.role == "tech":
        orders = orders.filter(technician=request.user)
    order = get_object_or_404(orders, pk=pk)
    return _download(request, certificate_doc(order))


@office_required
@require_safe
def plan_pdf(request, pk):
    building = get_object_or_404(Building, company=request.company, active=True, pk=pk)
    return _download(request, plan_doc(building))


# ------------------------------------------------------------- Portal síndico
def _live_link(token):
    link = get_object_or_404(
        ClientLink.objects.select_related("building", "company", "presentation"),
        token=token, active=True)
    if not link.live:
        raise Http404("Link do portal expirado.")
    return link


def _portal_actor(company):
    return (User.objects.filter(company=company, is_active=True, role="office").first()
            or User.objects.filter(company=company, is_active=True, role="owner").first())


@require_http_methods(["GET", "POST"])
def client_portal(request, token):
    link = _live_link(token)
    building, company = link.building, link.company
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "ticket":
            lift = get_object_or_404(Lift, company=company, building=building,
                                     active=True, pk=request.POST.get("lift") or 0)
            description = request.POST.get("description", "").strip()[:2000]
            name = request.POST.get("name", "").strip()[:120]
            if not description or not name:
                messages.error(request, "Informe seu nome e descreva o problema.")
            else:
                actor = _portal_actor(company)
                if not actor:
                    raise Http404
                ticket = Ticket.objects.create(
                    company=company, building=building, lift=lift,
                    origin="Portal do síndico (QR)", description=description,
                    priority=request.POST.get("priority") if request.POST.get("priority") in
                    ("normal", "high", "emergency") else "normal", opened_by=actor)
                send_whatsapp(company, building, building.manager_phone, "chamado_portal",
                              f"[DEMO] Novo chamado pelo portal: {building.name} · "
                              f"{lift.code} — {description[:120]}")
                messages.success(request, f"Chamado registrado (#{ticket.pk}). "
                                 "A conservadora já vê na tela de chamados.")
            return redirect("client_portal", token=token)
        if action in ("approve", "refuse"):
            name = request.POST.get("name", "").strip()[:120]
            with transaction.atomic():
                quote = get_object_or_404(
                    Quote.objects.select_for_update(), company=company,
                    building=building, active=True, status="sent",
                    pk=request.POST.get("quote") or 0)
                if not name:
                    messages.error(request, "Informe o nome de quem está decidindo.")
                    return redirect("client_portal", token=token)
                quote.status = "approved" if action == "approve" else "refused"
                quote.decided_at = timezone.now()
                quote.reason = (f"{'Aprovado' if action == 'approve' else 'Recusado'} "
                                f"pelo síndico no portal (demonstração) por {name}.")
                quote.save(update_fields=["status", "decided_at", "reason"])
                if quote.issue_id:
                    Issue.objects.filter(pk=quote.issue_id, company=company).update(
                        status=quote.status)
            send_whatsapp(company, building, building.manager_phone, "decisao_proposta",
                          f"[DEMO] Proposta {quote.number:05d} {quote.get_status_display().lower()} "
                          f"pelo portal do síndico ({building.name}).")
            messages.success(request, "Decisão registrada. Obrigado!" if action == "approve"
                             else "Recusa registrada. A conservadora foi avisada (modo teste).")
            return redirect("client_portal", token=token)
        raise Http404
    lifts = []
    for lift in Lift.objects.filter(company=company, building=building, active=True):
        last = Order.objects.filter(company=company, lift=lift, active=True,
                                    status="done").order_by("-finished_at", "-pk").first()
        nxt = Preventive.objects.filter(company=company, lift=lift, active=True,
                                        status__in=["scheduled", "route"]).order_by("scheduled").first()
        lifts.append({"lift": lift, "last": last, "next": nxt})
    quotes = Quote.objects.filter(company=company, building=building, active=True,
                                  status__in=["sent", "approved", "refused"]).order_by("-pk")[:5]
    for quote in quotes:
        quote.total_br = _money(quote.total)
    back = ""
    if link.presentation_id and link.presentation.live:
        back = reverse("demo", args=[link.presentation.token])
    return render(request, "extras/portal.html", {
        "link": link, "building": building, "company": company, "lifts": lifts,
        "quotes": quotes, "back": back,
        "tickets": Ticket.objects.filter(company=company, building=building,
                                         active=True).order_by("-pk")[:8],
        "reports": Order.objects.filter(company=company, building=building, active=True,
                                        status="done").order_by("-finished_at", "-pk")[:6],
        "cta": settings.WHATSAPP_CTA_NUMBER,
    })


@require_safe
def client_document(request, token, pk):
    link = _live_link(token)
    order = get_object_or_404(Order, company=link.company, building=link.building,
                              active=True, status="done", pk=pk)
    doc = make_report(order, None)
    if not doc.file:  # primeira emissão pode falhar; tenta de novo antes de desistir
        doc = make_report(order, None)
    if not doc.file:
        raise Http404("Relatório temporariamente indisponível.")
    return _download(request, doc)


@require_safe
def client_certificate(request, token, pk):
    link = _live_link(token)
    order = get_object_or_404(Order, company=link.company, building=link.building,
                              active=True, status="done", pk=pk)
    return _download(request, certificate_doc(order))


@require_safe
def client_plan(request, token):
    link = _live_link(token)
    return _download(request, plan_doc(link.building))


# ------------------------------------------------- Tela interna: portal + zap
@office_required
@GET_POST
def client_admin(request):
    buildings = Building.objects.filter(company=request.company, active=True).order_by("name")
    if request.method == "POST":
        building = get_object_or_404(buildings, pk=request.POST.get("building") or 0)
        action = request.POST.get("action")
        if action == "revoke":
            ClientLink.objects.filter(company=request.company, building=building,
                                      active=True).update(active=False)
            messages.success(request, "Link antigo revogado. Um novo foi gerado.")
        elif action == "whatsapp":
            link = get_client_link(request, building)
            phone = request.POST.get("phone", "")
            opt_in = request.POST.get("opt_in") == "1"
            log = send_whatsapp(
                request.company, building, phone, "link_portal",
                f"[DEMO Vértice Elevadores] Olá! Acompanhe visitas, abra chamado e "
                f"aprove propostas do {building.name} aqui: {portal_url(request, link)} "
                f"(demonstração, dados fictícios)", opt_in=opt_in)
            messages.success(request, f"WhatsApp em modo teste: {log.get_status_display()} "
                             f"— {log.detail}")
        return redirect("client_admin")
    rows = []
    for building in buildings:
        link = get_client_link(request, building)
        url = portal_url(request, link)
        rows.append({"building": building, "link": link, "url": url, "qr": _qr(url)})
    return render(request, "extras/client_admin.html", {
        "rows": rows, "real": settings.WHATSAPP_DEMO_REAL,
        "logs": MessageLog.objects.filter(company=request.company, active=True)
        .select_related("building").order_by("-pk")[:10]})


# ---------------------------------------------------------- Financeiro demo
def _charge_code(charge):
    if charge.method == "pix":
        return (f"PIX DEMONSTRATIVO — SEM VALOR REAL · {charge.building.name} · "
                f"{_money(charge.amount)} · venc. {charge.due:%d/%m/%Y} · "
                f"DEMO-{charge.pk:06d}")
    return (f"00000.00000 00000.000000 00000.000000 0 DEMO{charge.pk:06d} "
            f"(boleto demonstrativo, sem valor real)")


def generate_charges(company, competence):
    created = 0
    for contract in Contract.objects.filter(company=company, active=True, status="active"):
        due = competence.replace(day=min(contract.due_day, 28))
        charge, was_created = Charge.objects.get_or_create(
            company=company, contract=contract, competence=competence, active=True,
            defaults={"building": contract.building, "due": due,
                      "amount": contract.amount,
                      "method": "pix" if contract.pk % 2 else "boleto"})
        if was_created:
            charge.code = _charge_code(charge)
            charge.save(update_fields=["code"])
            created += 1
    return created


@office_required
@GET_POST
def finance(request):
    today = timezone.localdate()
    competence = today.replace(day=1)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "generate":
            created = generate_charges(request.company, competence)
            messages.success(request, f"{created} mensalidade(s) demonstrativa(s) gerada(s) "
                             "a partir dos contratos. Nenhuma cobrança real.")
        elif action in ("pay", "remind", "cancel"):
            charge = get_object_or_404(Charge, company=request.company, active=True,
                                       pk=request.POST.get("charge") or 0)
            if action == "pay" and charge.status in ("open", "overdue"):
                charge.status, charge.paid_at = "paid", timezone.now()
                charge.save(update_fields=["status", "paid_at"])
                audit(request, charge, "Baixou mensalidade (simulado)")
                messages.success(request, "Pagamento simulado registrado. Sem cobrança real.")
            elif action == "cancel" and charge.status != "paid":
                charge.status = "canceled"
                charge.save(update_fields=["status"])
                messages.success(request, "Mensalidade demonstrativa cancelada.")
            elif action == "remind" and charge.status in ("open", "overdue"):
                stage = min(charge.reminder_stage + 1, 3)
                labels = {1: "lembrete amigável", 2: "cobrança", 3: "aviso de inadimplência"}
                log = send_whatsapp(
                    request.company, charge.building, charge.building.manager_phone,
                    f"regua_{stage}",
                    f"[DEMO] {labels[stage].capitalize()}: mensalidade de "
                    f"{charge.building.name} ({_money(charge.amount)}) vence em "
                    f"{charge.due:%d/%m/%Y}. {charge.code}")
                charge.reminder_stage, charge.last_reminder = stage, timezone.now()
                charge.save(update_fields=["reminder_stage", "last_reminder"])
                messages.success(request, f"Régua etapa {stage} ({labels[stage]}): "
                                 f"{log.get_status_display()}.")
        return redirect("finance")
    Charge.objects.filter(company=request.company, active=True, status="open",
                          due__lt=today).update(status="overdue")
    charges = Charge.objects.filter(company=request.company, active=True) \
        .select_related("building", "contract").order_by("due", "pk")
    status = request.GET.get("status", "")
    if status:
        charges = charges.filter(status=status)
    totals = {row["status"]: row["total"] or Decimal(0) for row in
              Charge.objects.filter(company=request.company, active=True)
              .values("status").annotate(total=Sum("amount"))}
    billed = sum(totals.values(), Decimal(0)) - totals.get("canceled", Decimal(0))
    overdue = totals.get("overdue", Decimal(0))
    return render(request, "extras/finance.html", {
        "charges": charges, "status": status, "today": today,
        "open_total": _money(totals.get("open", Decimal(0))),
        "overdue_total": _money(overdue),
        "paid_total": _money(totals.get("paid", Decimal(0))),
        "default_rate": round(100 * overdue / billed) if billed else 0,
        "competence": competence})


@office_required
@require_safe
def finance_csv(request):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="financeiro-demo.csv"'
    writer = csv.writer(response, delimiter=";")
    writer.writerow(["condominio", "competencia", "vencimento", "valor", "metodo",
                     "status", "pago_em", "etapa_regua", "codigo_simulado"])
    for charge in Charge.objects.filter(company=request.company, active=True) \
            .select_related("building").order_by("due"):
        writer.writerow([charge.building.name, charge.competence.strftime("%m/%Y"),
                         charge.due.isoformat(), str(charge.amount).replace(".", ","),
                         charge.get_method_display(), charge.get_status_display(),
                         charge.paid_at.isoformat() if charge.paid_at else "",
                         charge.reminder_stage, charge.code])
    return response


urlpatterns = [
    path("sindico/<str:token>/", client_portal, name="client_portal"),
    path("sindico/<str:token>/relatorio/<int:pk>/", client_document, name="client_document"),
    path("sindico/<str:token>/certificado/<int:pk>/", client_certificate, name="client_certificate"),
    path("sindico/<str:token>/plano/", client_plan, name="client_plan"),
    path("portal-sindico/", client_admin, name="client_admin"),
    path("certificado/<int:pk>/pdf/", certificate_pdf, name="certificate_pdf"),
    path("plano/<int:pk>/pdf/", plan_pdf, name="plan_pdf"),
    path("financeiro/", finance, name="finance"),
    path("financeiro/csv/", finance_csv, name="finance_csv"),
]
