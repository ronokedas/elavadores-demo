"""Testa a jornada em uma empresa fictícia nova, sem alterar salas do apresentador."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def check_width(page):
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), page.url.split('?')[0]


def check_materials(page):
    manual = page.request.get(page.locator('a[href$=".pdf"]').get_attribute("href"))
    assert manual.ok and manual.body().startswith(b"%PDF")
    movie = page.request.get(page.locator("#watch").get_attribute("href"), headers={"Range": "bytes=0-99"})
    assert movie.status == 206 and b"ftyp" in movie.body()
    page.locator("#watch").click()
    page.wait_for_function("document.querySelector('video').currentTime > 0.2", timeout=7000)
    assert 90 < page.locator("video").evaluate("el => el.duration") < 110
    assert page.locator("video").evaluate("el => !el.muted && el.webkitAudioDecodedByteCount > 0")
    page.locator("video").evaluate("el => el.textTracks[0].mode = 'showing'")
    page.wait_for_function("document.querySelector('video').textTracks[0].cues?.length > 25")
    page.locator("#film button").click()
    print("Manual, vídeo, áudio e legendas em português confirmados.")


def main():
    port = next((line.split("=",1)[1] for line in Path(".env").read_text().splitlines()
                 if line.startswith("APP_PORT=")), "8190")
    base = "http://127.0.0.1:" + port
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("DEMO_BROWSER", "chrome"),
                                     args=["--enable-unsafe-swiftshader"])
        desktop = browser.new_page(base_url=base, viewport={"width":1366,"height":920}, locale="pt-BR")
        desktop.set_default_timeout(8000)
        assert desktop.goto(base + "/demo/").ok
        check_materials(desktop)
        desktop.locator('button[value="office"]').click()
        desktop.locator(".change-role").click()
        desktop.locator("#share-room").click()
        assert desktop.locator(".invite img").evaluate("el=>el.naturalWidth>100")
        invitation = desktop.locator(".invite input").input_value()
        desktop.locator('button[value="office"]').click()
        lan = urlsplit(invitation)
        phone = browser.new_page(base_url=f"{lan.scheme}://{lan.netloc}", viewport={"width":360,"height":780},locale="pt-BR",is_mobile=True,has_touch=True)
        phone.set_default_timeout(8000)
        assert phone.goto(invitation).ok
        check_width(phone)
        phone.locator(".intro-hero button").click()
        check_width(phone)
        phone.locator("button[value=open]").first.click()
        phone.locator('[name="confirmed"]').check()
        phone.locator('[name="result_0"][value="na"]').check()
        phone.locator("#sample").click()
        assert phone.locator('[name="result_0"]:checked').input_value() == "na"
        assert phone.locator('[name="result_6"]:checked').input_value() == "fail"
        phone.locator('[name="notes_6"]').fill("Folga na porta do térreo. Orçar ajuste.")
        phone.locator('[name="without_photo"]').check()
        phone.select_option('[name="situation"]', "stopped")
        phone.fill('[name="next_action"]', "Solicitar orçamento para o ajuste da porta.")
        check_width(phone)
        phone.locator("#submit-visit").click()
        phone.wait_for_url("**/ordens/*/")
        check_width(phone)
        pdf = phone.locator('a[href*="/relatorios/"][href*="/pdf/"]').first.get_attribute("href")
        report = phone.request.get(pdf)
        assert report.body().startswith(b"%PDF")
        assert desktop.request.get(base + pdf).body() == report.body()
        assert phone.request.get("/propostas/").status == 403
        desktop.reload()
        desktop.locator("#pendencias .btn.primary").first.click()
        assert "Folga" in desktop.input_value('[name="items-0-description"]')
        for field, value in [("items-0-description","Ajuste da porta do térreo"),("items-0-price","180,00"),
                             ("labor","120,00"),("deadline","3 dias úteis"),("terms","Após o serviço")]:
            desktop.fill('[name="'+field+'"]', value)
        desktop.locator("#quote-form .actions button").click()
        assert "300,00" in desktop.locator(".com-total").inner_text()
        proposal = desktop.locator('a.btn.primary[href*="/pdf/"]').get_attribute("href")
        assert desktop.request.get(base + proposal).body().startswith(b"%PDF")
        desktop.locator("button[value=send]").click()
        desktop.locator("button[value=owner]").click()
        desktop.fill("#reason","Reparo autorizado pelo síndico na simulação.")
        desktop.locator("button[value=approve]").click()
        desktop.select_option("#tech",index=1)
        desktop.locator("button[value=execute]").click()
        desktop.wait_for_url("**/ordens/*/")
        phone.locator(".change-role").click()
        phone.locator('.persona-list [value="tech"]').click()
        phone.locator(".field-order").first.wait_for()
        check_width(phone)
        phone.locator(".field-order a").last.click()
        assert "Ajuste da porta" in phone.locator("main").inner_text()
        assert "300,00" not in phone.locator("main").inner_text()
        check_width(phone)
        print("Sala compartilhada, visita, PDFs, proposta e OS de execução verificadas em dois navegadores.")
        for path in ["/","/preventivas/","/chamados/","/ordens/","/propostas/","/contratos/","/alertas/"]:
            desktop.set_viewport_size({"width":360,"height":780})
            assert desktop.goto(base+path).ok
            check_width(desktop)
        print("Largura de 360 px confirmada.")
        browser.close()


if __name__ == "__main__":
    main()
