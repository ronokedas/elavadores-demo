// Preserve only this tab's draft. Photos stay in the input while the request is retried.
function setupVisit(form: HTMLFormElement) {
  type Control = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
  const get = (name: string) => form.elements.namedItem(name) as HTMLInputElement;
  const mode = get("mode").value;
  const storageKey = "visit:" + form.dataset.key;
  const err = document.querySelector<HTMLElement>("#visit-error")!;
  const network = document.querySelector<HTMLElement>("#visit-network")!;
  const submit = document.querySelector<HTMLButtonElement>("#submit-visit")!;
  const items = Array.from(form.querySelectorAll<HTMLFieldSetElement>(".ops-item"));
  const canvas = form.querySelector<HTMLCanvasElement>("canvas");
  const ctx = canvas?.getContext("2d");
  const waiting = form.dataset.required === "1";
  let submitting = false;
  let dirty = false;
  let signed = false;
  let draftSaved = false;

  function networkStatus() {
    network.hidden = navigator.onLine;
    network.textContent = "Sem conexão. Mantenha esta página aberta. Envie novamente quando a internet voltar.";
  }
  window.addEventListener("online", networkStatus);
  window.addEventListener("offline", networkStatus);
  networkStatus();

  function saveDraft() {
    dirty = true;
    const data: Record<string, string> = {};
    new FormData(form).forEach((value, name) => {
      if (typeof value === "string" && name !== "csrfmiddlewaretoken") data[name] = value;
    });
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(data));
      draftSaved = true;
    } catch {
      draftSaved = false;
    }
  }

  function restoreDraft() {
    try {
      const draft = JSON.parse(sessionStorage.getItem(storageKey) || "null");
      if (!draft || draft.mode !== mode) return;
      for (const el of Array.from(form.elements) as Control[]) {
        if (!el.name || !(el.name in draft) || el.type === "file" ||
            ["csrfmiddlewaretoken", "mode", "revision", "without_photo"].includes(el.name)) continue;
        if (el instanceof HTMLInputElement && ["radio", "checkbox"].includes(el.type)) {
          el.checked = draft[el.name] === el.value;
        } else el.value = draft[el.name];
      }
      if (canvas && ctx && draft.signature?.startsWith("data:image/png;base64,")) {
        const image = new Image();
        image.onload = () => {
          if (get("signature").value === draft.signature) {
            ctx.drawImage(image, 0, 0);
            signed = true;
          }
        };
        image.src = draft.signature;
      }
      dirty = true;
      draftSaved = true;
      if (navigator.onLine) {
        network.hidden = false;
        network.textContent = "Rascunho recuperado. Confira o preenchimento e selecione novamente as fotos, se houver.";
      }
    } catch { /* Private mode may limit storage. The live form remains intact. */ }
  }

  function refresh() {
    if (mode !== "sign") {
      let done = 0;
      let failures = 0;
      for (const item of items) {
        const checked = item.querySelector<HTMLInputElement>("input:checked");
        const fail = checked?.value === "fail";
        const details = item.querySelector<HTMLElement>(".ops-failure")!;
        if (checked) done++;
        if (fail) failures++;
        details.hidden = !fail;
        details.querySelector("textarea")!.required = fail;
      }
      form.querySelector("progress")!.value = done;
      form.querySelector("output")!.value = done + " de " + items.length;
      const photos = Array.from(get("photo").files || []);
      const confirm = failures > 0 && form.dataset.photo !== "1" && photos.length === 0;
      form.querySelector<HTMLElement>("#without-photo")!.hidden = !confirm;
      get("without_photo").required = confirm;
      if (!confirm) get("without_photo").checked = false;
      get("photo").setCustomValidity(photos.length > 3 ? "Selecione até três fotos." :
        photos.some(file => file.size > 8 * 1024 * 1024) ? "Cada foto pode ter até 8 MB." : "");
      get("next_action").required = ["restricted", "stopped"].includes(get("situation").value);
    }
    if (mode !== "correct") {
      const present = mode === "sign" || get("present").checked;
      if (mode !== "sign") {
        form.querySelector<HTMLElement>("#absence")!.hidden = present;
        get("absence").required = !present;
        const hint = form.querySelector<HTMLElement>("#signature-hint");
        if (hint) hint.hidden = present;
      }
      form.querySelector<HTMLElement>("#signature-panel")!.hidden = !present;
      get("receiver").required = present;
      if (!submitting) submit.textContent = !present && waiting ? "Salvar e aguardar assinatura" : "Concluir visita";
    }
  }

  form.querySelector('#sample')?.addEventListener('click', () => {
    const empty = items.filter(item => !item.querySelector('input:checked'))
    const target = empty.find(item => item.querySelector('legend')?.textContent?.includes('Portas de pavimento')) ?? empty[0]
    const status = form.querySelector<HTMLElement>('.sample-check small')!
    if (!target) {
      status.textContent = 'Todos os itens já foram respondidos. Você pode alterar cada resposta.'
      return
    }
    for (const item of empty) {
      const value = item === target ? 'fail' : 'ok'
      item.querySelector<HTMLInputElement>('input[value="' + value + '"]')!.checked = true
    }
    target.querySelector('textarea')!.value ||= 'Ajuste necessário no componente inspecionado (simulação).'
    status.textContent = 'Exemplo preenchido. Confira a falha e escolha a situação final da visita.'
    refresh()
    saveDraft()
    target.scrollIntoView({block:'center'})
    target.querySelector<HTMLInputElement>('input:checked')!.focus({preventScroll:true})
  })

  if (canvas && ctx) {
    let drawing = false;
    let moved = false;
    const point = (event: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      return [(event.clientX - rect.left) * canvas.width / rect.width,
              (event.clientY - rect.top) * canvas.height / rect.height] as const;
    };
    ctx.strokeStyle = "#162c48";
    ctx.lineCap = ctx.lineJoin = "round";
    ctx.lineWidth = 5;
    canvas.addEventListener("pointerdown", event => {
      if (submitting || !event.isPrimary) return;
      canvas.setPointerCapture(event.pointerId);
      drawing = true;
      moved = false;
      ctx.beginPath();
      ctx.moveTo(...point(event));
    });
    canvas.addEventListener("pointermove", event => {
      if (!drawing || !event.isPrimary) return;
      ctx.lineTo(...point(event));
      ctx.stroke();
      moved = true;
    });
    canvas.addEventListener("lostpointercapture", event => {
      if (!drawing || !event.isPrimary) return;
      drawing = false;
      if (moved) {
        signed = true;
        get("signature").value = canvas.toDataURL("image/png");
        saveDraft();
      }
    });
    form.querySelector("#clear-signature")!.addEventListener("click", () => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      signed = false;
      get("signature").value = "";
      saveDraft();
    });
  }

  function error(text: string) {
    err.hidden = false;
    err.textContent = text;
    err.focus();
  }

  restoreDraft();
  refresh();
  form.addEventListener("input", () => { refresh(); saveDraft(); });
  form.addEventListener("change", () => { refresh(); saveDraft(); });
  window.addEventListener("beforeunload", event => {
    if (dirty && (!draftSaved || get("photo")?.files?.length)) {
      event.preventDefault();
      event.returnValue = true;
    }
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (submitting) return;
    err.hidden = true;
    saveDraft();
    const payload = new FormData(form);
    if (mode !== "correct") {
      if (mode === "sign" || get("present").checked) {
        if (!signed) return error("Peça ao responsável para assinar no quadro acima.");
      } else payload.delete("signature");
    }
    if (!navigator.onLine) return error("Sem conexão. Seu preenchimento permanece nesta tela. Tente enviar novamente.");
    submitting = true;
    const label = submit.textContent;
    submit.textContent = "Salvando visita…";
    submit.disabled = true;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 60000);
    const fields = Array.from(form.querySelectorAll<HTMLInputElement>("input, select, textarea, #clear-signature"));
    fields.forEach(el => el.disabled = true);
    try {
      const response = await fetch(form.action, {
        method: "POST", body: payload, headers: {Accept: "application/json"}, signal: controller.signal,
      });
      if (response.redirected || response.status === 403 || response.status === 404) {
        return error("O acesso à ordem mudou. Confira sua sessão antes de tentar novamente.");
      }
      if (response.status === 413) return error("O envio ultrapassou o limite. Selecione fotos menores.");
      const data = await response.json();
      if (!response.ok || !data.url) return error(data.error || "Não foi possível confirmar o envio. Tente novamente.");
      dirty = false;
      try { sessionStorage.removeItem(storageKey); } catch { /* Storage unavailable */ }
      window.location.assign(data.url);
    } catch {
      error("Envio não confirmado. Seus dados continuam nesta tela. Verifique a conexão e tente novamente.");
    } finally {
      window.clearTimeout(timeout);
      submitting = false;
      fields.forEach(el => el.disabled = false);
      submit.disabled = false;
      submit.textContent = label;
    }
  });
}

function setupTicket() {
  const building = document.querySelector<HTMLSelectElement>("#id_building")!;
  const lift = document.querySelector<HTMLSelectElement>("#id_lift")!;
  const options = Array.from(lift.options);
  const byLift = JSON.parse(document.getElementById("lift-map")!.textContent!);
  function filterLifts() {
    const selected = lift.value;
    lift.replaceChildren(...options.filter(opt => !opt.value || String(byLift[opt.value]) === building.value));
    lift.value = String(byLift[selected]) === building.value ? selected : "";
  }
  building.addEventListener("change", filterLifts);
  filterLifts();
}

const visitForm = document.querySelector<HTMLFormElement>("#visit");
if (visitForm) setupVisit(visitForm);
if (document.querySelector("#ticket-form")) setupTicket();
