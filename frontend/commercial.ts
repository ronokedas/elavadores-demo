const form = document.querySelector<HTMLFormElement>('#quote-form')
if (form) {
  form.querySelector('#quote-add')?.addEventListener('click', () => {
    const template = form.querySelector<HTMLTemplateElement>('#quote-template')
    const count = form.querySelector<HTMLInputElement>('input[name$="-TOTAL_FORMS"]')
    if (!template || !count || Number(count.value) >= 50) return
    form.querySelector('#quote-rows')?.insertAdjacentHTML('beforeend', template.innerHTML.replaceAll('__prefix__', count.value))
    count.value = String(Number(count.value) + 1)
  })
  form.addEventListener('click', event => {
    const target = event.target as HTMLElement
    const row = target.closest('[data-remove]')?.closest('.com-row')
    const count = form.querySelector<HTMLInputElement>('input[name$="-TOTAL_FORMS"]')
    const rows = form.querySelectorAll<HTMLElement>('.com-row')
    if (!row || !count || rows.length <= 1) return
    row.remove()
    form.querySelectorAll<HTMLElement>('.com-row').forEach((remaining, index) => {
      remaining.querySelectorAll('input, label').forEach(element => {
        for (const attribute of ['for', 'name', 'id']) {
          const value = element.getAttribute(attribute)
          if (value) element.setAttribute(attribute, value.replace(/items-\d+-/, 'items-' + index + '-'))
        }
      })
    })
    count.value = String(rows.length - 1)
    form.dispatchEvent(new Event('input'))
  })
  form.addEventListener('input', () => {
    const read = (field: HTMLInputElement | null) => Number(field?.value.replace(',', '.') || '0') || 0
    let sum = read(form.querySelector('input[name="labor"]'))
    form.querySelectorAll<HTMLInputElement>('input[name$="-price"]').forEach(price => {
      sum += read(price) * read(form.querySelector('input[name="' + price.name.replace(/-price$/, '-quantity') + '"]'))
    })
    const total = form.querySelector<HTMLOutputElement>('#quote-total')
    if (total) total.value = sum.toLocaleString('pt-BR', {style: 'currency', currency:'BRL'})
  })
}
document.querySelectorAll<HTMLButtonElement>('[data-copy], #copy-summary').forEach(button => {
  button.addEventListener('click', async () => {
    const field = document.querySelector<HTMLTextAreaElement>(button.dataset.copy || '#summary')
    if (!field) return
    field.select()
    if (navigator.clipboard) await navigator.clipboard.writeText(field.value)
    else document.execCommand('copy')
  })
})
