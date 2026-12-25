from datetime import timedelta
from io import BytesIO
from zipfile import ZipFile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Building, Company, Lift, Presentation, Preventive, User
from .routines import generate
from .scenario import clear, seed


class DemoTests(TestCase):
    def setUp(self):
        self.demo = Company.objects.create(name='Conservadora fictícia', demo=True)
        self.other = Company.objects.create(name='Empresa independente')
        self.host = User.objects.create_user(username='host', password='local-test-password', host=True,
                                             role='owner', company=self.demo)
        seed(self.demo)
        self.room = Presentation.objects.create(company=self.demo, expires=timezone.now()+timedelta(hours=2))

    def enter(self, role):
        url = reverse('demo', args=[self.room.token])
        self.assertEqual(self.client.post(url, {'role':role}).status_code, 302)
        return url

    def test_demo_scope_and_revocation(self):
        other = Building.objects.create(company=self.other, name='Outro condomínio')
        url = self.enter('owner')
        self.assertEqual(self.client.get(reverse('building', args=[other.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('presenter')).status_code, 403)
        self.enter('tech')
        self.assertEqual(self.client.get(reverse('quotes')).status_code, 403)
        self.room.active = False
        self.room.save(update_fields=['active'])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertRedirects(self.client.get(reverse('order_list')), reverse('login'))

    def test_self_service_rooms_and_profile_switch(self):
        from django.test import Client
        url = reverse('intro')
        self.assertContains(self.client.get(url), 'Testar a demo agora')
        self.assertEqual(self.client.post(url, {'role':'host'}).status_code, 404)
        self.assertEqual(Presentation.objects.count(), 1)
        self.assertRedirects(self.client.post(url, {'role':'tech','tour':'1'}),
                             reverse('preventive_list')+'?status=scheduled')
        room = Presentation.objects.get(self_service=True)
        self.assertTrue(room.live)
        self.assertNotEqual(room.company_id, self.demo.pk)
        self.assertEqual(self.client.get(reverse('quotes')).status_code, 403)
        self.client.post(url, {'role':'office'})
        self.assertEqual(self.client.session['presentation']['id'], room.pk)
        self.assertEqual(self.client.get(reverse('quotes')).status_code, 200)
        self.assertEqual(self.client.get(reverse('presenter')).status_code, 403)
        other = Client()
        other.post(url, {'role':'owner'})
        self.assertNotEqual(other.session['presentation']['id'], room.pk)
        self.assertEqual(other.get(reverse('building', args=[Building.objects.filter(company=room.company).first().pk])).status_code, 404)
        self.assertEqual(other.post(reverse('demo', args=[room.token]), {'role':'tech'}).status_code, 302)
        self.assertEqual(other.session['presentation']['id'], room.pk)
        self.room.refresh_from_db()
        self.assertTrue(self.room.live)

    def test_guided_visit_after_month_completed(self):
        url = reverse('demo', args=[self.room.token])
        data = {'role':'tech', 'tour':'1'}
        pending = Preventive.objects.filter(company=self.demo).exclude(status='done')
        pending.filter(status='scheduled').update(status='done')
        self.assertRedirects(self.client.post(url, data), reverse('preventive_list')+'?status=route')
        pending.filter(status='route').update(status='done')
        self.assertRedirects(self.client.post(url, data), reverse('preventive_list')+'?status=late')
        pending.update(status='done')
        self.assertContains(self.client.post(url, data, follow=True), 'Não há preventivas pendentes')

    @override_settings(LAN_ONLY=True, DEMO_ABERTA=False)
    def test_public_landing_is_opt_in_for_guest_server(self):
        self.assertEqual(self.client.get(reverse('intro')).status_code, 404)
        with self.settings(DEMO_ABERTA=True):
            self.assertContains(self.client.get(reverse('intro')), 'Manual PDF')
            self.client.post(reverse('intro'), {'role':'owner'})
            self.assertEqual(self.client.get(reverse('presenter')).status_code, 403)
            self.assertEqual(self.client.get(reverse('login')).status_code, 403)
            self.assertRedirects(self.client.post(reverse('logout')), reverse('intro'))

    @override_settings(LAN_ONLY=True)
    def test_lan_does_not_accept_regular_session(self):
        self.client.force_login(self.host)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 404)
        self.assertEqual(self.client.get(reverse('login')).status_code, 404)

    def test_reseed_and_schedule_do_not_duplicate(self):
        for _ in range(2):
            generate(self.demo)
        self.assertEqual(Preventive.objects.filter(company=self.demo, month=timezone.localdate().replace(day=1)).count(), 9)
        clear(self.demo)
        seed(self.demo)
        self.assertEqual(Building.objects.filter(company=self.demo, active=True).count(), 5)
        self.assertEqual(Lift.objects.filter(company=self.demo, active=True).count(), 9)
        self.assertEqual(User.objects.filter(company=self.demo, guest=True).count(), 3)

    def test_csv_batch_and_export(self):
        self.client.force_login(self.host)
        template = self.client.get(reverse('import_csv')+'?modelo=1')
        self.assertEqual(template.status_code, 200)
        header, row = template.content.decode('utf-8-sig').splitlines()[:2]
        lines = [header] + [str(i)+row for i in range(100)]
        payload = SimpleUploadedFile('carteira.csv', ('\n'.join(lines)).encode(), content_type='text/csv')
        response = self.client.post(reverse('import_csv'), {'file':payload})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['imported'], 100)
        exported = self.client.get(reverse('export_csv'))
        self.assertEqual(exported.status_code, 200)
        with ZipFile(BytesIO(b''.join(exported.streaming_content))) as archive:
            self.assertGreaterEqual(len(archive.namelist()), 5)

    def test_quote_generation_decision_and_execution(self):
        from .models import Quote

        self.client.force_login(self.host)
        lift = Lift.objects.filter(company=self.demo, active=True).first()
        tomorrow = (timezone.localdate()+timedelta(days=1)).isoformat()
        response = self.client.post(reverse('quote_new'), {
            'lift':lift.pk, 'labor':'250,00', 'deadline':'4 dias úteis', 'valid_until':tomorrow,
            'terms':'Proposta para o cenário fictício.', 'items-TOTAL_FORMS':'1',
            'items-INITIAL_FORMS':'0', 'items-MIN_NUM_FORMS':'1', 'items-MAX_NUM_FORMS':'50',
            'items-0-description':'Operador de porta', 'items-0-quantity':'2', 'items-0-price':'159,50',
        })
        self.assertEqual(response.status_code, 302)
        quote = Quote.objects.filter(company=self.demo, status='draft').get()
        self.assertEqual(str(quote.total), '569.00')
        pdf = self.client.get(reverse('quote_pdf', args=[quote.pk]))
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(b''.join(pdf.streaming_content).startswith(b'%PDF'))
        for action in ('send','approve','execute'):
            response = self.client.post(reverse('quote', args=[quote.pk]), {'action':action, 'reason':'Teste'})
            self.assertEqual(response.status_code, 302)
        quote.refresh_from_db()
        self.assertEqual(quote.status, 'approved')
        self.assertEqual(quote.execution_order.kind, 'execution')


class ExtrasDemoTests(TestCase):
    """Portal do síndico, financeiro simulado, WhatsApp teste e PDFs PA."""

    def setUp(self):
        self.demo = Company.objects.create(name='Conservadora fictícia', demo=True)
        seed(self.demo)
        self.room = Presentation.objects.create(
            company=self.demo, expires=timezone.now() + timedelta(hours=2))

    def test_sindico_card_opens_portal_and_approves_quote(self):
        from .models import Quote, Ticket
        response = self.client.post(reverse('demo', args=[self.room.token]),
                                    {'role': 'sindico'})
        self.assertEqual(response.status_code, 302)
        portal = self.client.get(response.url)
        self.assertContains(portal, 'Portal do síndico')
        self.assertContains(portal, 'Abrir chamado pelo QR Code')
        # chamado pelo portal cai na operação
        from .models import Building
        building = Building.objects.filter(company=self.demo, active=True).first()
        lift = building.lift_set.filter(active=True).first() if hasattr(building, 'lift_set') else None
        from .models import Lift
        lift = Lift.objects.filter(company=self.demo, building=building, active=True).first()
        self.client.post(response.url, {'action': 'ticket', 'name': 'Maria Síndica',
                                        'lift': lift.pk, 'priority': 'high',
                                        'description': 'Porta travando (teste)'})
        self.assertTrue(Ticket.objects.filter(
            company=self.demo, origin='Portal do síndico (QR)').exists())
        # aprovação da proposta enviada pelo portal do prédio certo
        quote = Quote.objects.get(company=self.demo, status='sent')
        self.client.post(reverse('demo', args=[self.room.token]),
                         {'role': 'sindico', 'quote': quote.pk})
        from .models import ClientLink
        link = ClientLink.objects.filter(company=self.demo, building=quote.building,
                                         active=True).latest('pk')
        self.client.post(reverse('client_portal', args=[link.token]),
                         {'action': 'approve', 'quote': quote.pk, 'name': 'Maria Síndica'})
        quote.refresh_from_db()
        self.assertEqual(quote.status, 'approved')
        self.assertIn('portal', quote.reason)

    def test_finance_simulated_flow_and_csv(self):
        from .models import Charge
        self.client.post(reverse('demo', args=[self.room.token]), {'role': 'owner'})
        page = self.client.get(reverse('finance'))
        self.assertContains(page, 'Financeiro simples')
        self.assertContains(page, 'nenhum Pix/boleto real')
        self.assertGreaterEqual(Charge.objects.filter(company=self.demo).count(), 10)
        charge = Charge.objects.filter(company=self.demo, status__in=['open','overdue']).first()
        self.client.post(reverse('finance'), {'action': 'remind', 'charge': charge.pk})
        charge.refresh_from_db()
        self.assertEqual(charge.reminder_stage, 1)
        self.client.post(reverse('finance'), {'action': 'pay', 'charge': charge.pk})
        charge.refresh_from_db()
        self.assertEqual(charge.status, 'paid')
        csv = self.client.get(reverse('finance_csv'))
        self.assertEqual(csv.status_code, 200)
        self.assertIn('condominio', csv.content.decode())

    def test_whatsapp_test_mode_never_sends_without_optin(self):
        from .extras import send_whatsapp
        from .models import Building
        building = Building.objects.filter(company=self.demo, active=True).first()
        log = send_whatsapp(self.demo, building, '91 90000-0001', 'teste', 'oi')
        self.assertEqual(log.status, 'simulated')
        log = send_whatsapp(self.demo, building, '123', 'teste', 'oi', opt_in=True)
        self.assertEqual(log.status, 'blocked')

    def test_certificate_and_plan_pdfs(self):
        from .models import Building, Order
        self.client.post(reverse('demo', args=[self.room.token]), {'role': 'owner'})
        order = Order.objects.filter(company=self.demo, status='done').first()
        cert = self.client.get(reverse('certificate_pdf', args=[order.pk]))
        self.assertEqual(cert.status_code, 200)
        self.assertEqual(cert['Content-Type'], 'application/pdf')
        building = Building.objects.filter(company=self.demo, active=True).first()
        # certificado e relatório da mesma OS coexistem
        report = self.client.get(reverse('report_pdf', args=[order.pk]))
        self.assertEqual(report.status_code, 200)
        plan = self.client.get(reverse('plan_pdf', args=[building.pk]))
        self.assertEqual(plan.status_code, 200)
        self.assertEqual(plan['Content-Type'], 'application/pdf')

    def test_welcome_shows_mockup_direction(self):
        page = self.client.get(reverse('intro')) if False else None
        from django.test import override_settings
        with override_settings(LAN_ONLY=True, DEMO_ABERTA=True):
            page = self.client.get(reverse('intro'))
        self.assertContains(page, '20+ ANOS')
        self.assertContains(page, 'síndico aprova')
        self.assertContains(page, 'Falar com o Rosano')
        self.assertContains(page, 'Síndico')
