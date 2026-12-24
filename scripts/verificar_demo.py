"""Ensaio local em duas sessões de Chromium. Usa apenas a empresa fictícia."""
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

env = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines() if "=" in line)
base = f"http://localhost:{env['APP_PORT']}"
urls = ["/", "/condominios/", "/elevadores/", "/contratos/", "/preventivas/", "/chamados/",
        "/ordens/", "/propostas/", "/alertas/", "/configuracoes/", "/configuracoes/importar/"]

with sync_playwright() as pw:
    browser = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
    operator = browser.new_page(viewport={"width":1440, "height":1000})
    operator.goto(base + "/login/")
    operator.locator("[name=email]").fill(env["PRESENTER_EMAIL"])
    operator.locator("[name=password]").fill(env["PRESENTER_PASSWORD"])
    operator.get_by_role("button", name="Entrar", exact=True).click()
    operator.wait_for_url(base + "/", timeout=5000)
    for path in urls:
        response = operator.goto(base + path)
        assert response.status == 200 and "/login/" not in operator.url, (path, response.status, operator.url)
    operator.goto(base)
    operator.locator("#elevador canvas").wait_for(timeout=12000)
    operator.screenshot(path=".omx/painel-integrado.png")
    operator.goto(base + "/apresentador/")
    operator.get_by_role("button", name="Iniciar apresentação").or_(operator.get_by_role("button", name="Gerar novo link")).click()
    lan = operator.locator("input[readonly]").input_value()
    parsed = urlsplit(lan)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    visitor = browser.new_page(viewport={"width":360, "height":780}, is_mobile=True, has_touch=True)
    try:
        assert visitor.goto(origin + "/login/").status == 404
        assert visitor.goto(lan).status == 200
        visitor.get_by_role("button", name="Técnico", exact=True).click()
        assert visitor.request.get(origin + "/propostas/").status == 403
        assert visitor.request.get(origin + "/apresentador/").status == 403
        visitor.goto(origin + "/preventivas/")
        start = time.monotonic()
        visitor.get_by_role("button", name="Iniciar visita", exact=True).first.click()
        if not visitor.locator("#visit").count():
            visitor.locator('button[value=start]').click()
        visitor.locator("[name=confirmed]").check()
        options = visitor.locator('input[type=radio][value=ok]')
        for radio in options.all():
            radio.check()
        visitor.locator('input[name="result_6"][value="fail"]').check()
        visitor.locator('[name="notes_6"]').fill("Folga observada na porta de pavimento durante o ensaio.")
        visitor.locator('[name="photo"]').set_input_files("static/3d/vista.webp")
        visitor.locator("[name=situation]").select_option("released")
        assert visitor.evaluate("document.documentElement.scrollWidth <= 360")
        visitor.locator("#submit-visit").click()
        visitor.wait_for_url("**/ordens/*/")
        order_id = visitor.url.rstrip("/").split("/")[-1]
        pdf = visitor.request.get(origin + f"/relatorios/{order_id}/pdf/")
        assert pdf.ok and pdf.body().startswith(b"%PDF"), (pdf.status, pdf.headers.get("content-type"))
        elapsed = time.monotonic() - start
        assert elapsed < 120
        host_pdf = operator.request.get(base + f"/relatorios/{order_id}/pdf/")
        assert host_pdf.ok and host_pdf.body() == pdf.body()
        print(f"Visita em Chromium 360 px, relatório nos dois perfis: {elapsed:.1f} segundos.")
    finally:
        operator.goto(base + "/apresentador/")
        operator.get_by_role("button", name="Encerrar acesso").click()
    assert visitor.request.get(origin + "/ordens/").status == 404
    assert visitor.request.get(lan).status == 404
    print("Navegação de gestor, WebGL, acesso LAN, restrições de técnico e revogação verificados.")
