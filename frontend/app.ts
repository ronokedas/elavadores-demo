import { createIcons, icons } from 'lucide'

createIcons({icons})
const film = document.querySelector<HTMLDialogElement>('#film')
const video = film?.querySelector('video')
document.querySelector('#watch')?.addEventListener('click', event => {
  if (!film?.showModal || !video) return
  event.preventDefault()
  film.showModal()
  video.play().catch(() => {})
})
film?.addEventListener('close', () => video?.pause())
const copyInvite = document.querySelector<HTMLButtonElement>('#copy-invite')
document.querySelector('#share-room')?.addEventListener('click', () => {
  document.querySelector<HTMLDetailsElement>('#sala')!.open = true
})
copyInvite?.addEventListener('click', async () => {
  const field = document.querySelector<HTMLInputElement>('.invite input')!
  field.select()
  try {
    await navigator.clipboard.writeText(field.value)
    copyInvite.textContent = 'Link copiado'
  } catch {
    copyInvite.textContent = document.execCommand('copy') ? 'Link copiado' : 'Selecione e copie o link'
  }
})
const veil = document.querySelector<HTMLElement>('.veil')
const open = document.querySelector<HTMLElement>('.menu-open')
function menu(active: boolean) {
  document.body.classList.toggle('menu-active', active)
  if (veil) veil.hidden = !active
  open?.setAttribute('aria-expanded', String(active))
}
open?.addEventListener('click', () => menu(true))
document.querySelector('.menu-close')?.addEventListener('click', () => menu(false))
veil?.addEventListener('click', () => menu(false))
document.addEventListener('keydown', event => { if (event.key === 'Escape') menu(false) })
document.querySelectorAll('.notice button').forEach(button => button.addEventListener('click', () => button.parentElement?.remove()))
