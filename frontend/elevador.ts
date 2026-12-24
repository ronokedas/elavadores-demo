const mount = document.querySelector<HTMLElement>('#elevador')
if (mount) {
  const card = mount.closest<HTMLElement>('.scene-card')!
  const toggle = card.querySelector<HTMLButtonElement>('.scene-toggle')!
  toggle.addEventListener('click', () => toggle.setAttribute('aria-expanded', String(card.classList.toggle('expanded'))))
  const motion = matchMedia('(prefers-reduced-motion: reduce)')
  const observer = new IntersectionObserver(async ([entry]) => {
    if (!entry.isIntersecting) return
    observer.disconnect()
    if (motion.matches) return
    const canvas = document.createElement('canvas')
    canvas.setAttribute('aria-hidden', 'true')
    const context = canvas.getContext('webgl2', {antialias:true})
    if (!context) return
    try {
      const {loadScene} = await import('./cena/modelo')
      const draw = await loadScene(canvas, context)
      let focus = 0
      let wanted = 0
      let frame = 0
      function render() {
        if (!mount?.clientWidth || !mount.clientHeight) return
        focus += (wanted - focus) * .14
        draw(mount.clientWidth, mount.clientHeight, focus, 0)
        if (Math.abs(focus - wanted) > .004) frame = requestAnimationFrame(render)
      }
      mount.append(canvas)
      new ResizeObserver(render).observe(mount)
      if (mount.dataset.fault === 'door') {
        const button = document.createElement('button')
        button.className = 'scene-part'
        button.textContent = 'Porta de pavimento'
        button.setAttribute('aria-pressed', 'false')
        card.append(button)
        button.addEventListener('click', () => {
          wanted = wanted ? 0 : 1
          button.setAttribute('aria-pressed', String(!!wanted))
          cancelAnimationFrame(frame)
          render()
        })
      }
    } catch {
      canvas.remove()
    }
  })
  observer.observe(mount)
}
