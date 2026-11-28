import { useEffect, useRef } from 'react'

/** One shared tooltip layer triggered by elements with `data-tip`. */
export function TooltipLayer() {
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const el = ref.current
    if (!el || window.matchMedia('(hover: none)').matches) return

    const hide = () => {
      el.classList.remove('show')
      try {
        el.hidePopover()
      } catch {
        /* not showing */
      }
    }

    const show = (target: Element) => {
      const text = target.getAttribute('data-tip')
      if (!text) return hide()
      el.textContent = text
      el.classList.remove('show')
      try {
        el.hidePopover()
        el.showPopover()
      } catch {
        /* popover API unavailable: tooltip simply stays hidden */
      }
      const r = target.getBoundingClientRect()
      const w = el.offsetWidth
      const h = el.offsetHeight
      let top = r.top - 8 - h
      if (top < 8) top = r.bottom + 8
      const left = Math.max(8, Math.min(r.left + r.width / 2 - w / 2, window.innerWidth - w - 8))
      el.style.left = `${left}px`
      el.style.top = `${top}px`
      requestAnimationFrame(() => el.classList.add('show'))
    }

    const tipOf = (t: EventTarget | null) => (t instanceof Element ? t.closest('[data-tip]') : null)

    const onOver = (e: PointerEvent) => {
      if (e.pointerType === 'touch') return
      const t = tipOf(e.target)
      if (t) show(t)
      else hide()
    }
    const onFocusIn = (e: FocusEvent) => {
      const t = tipOf(e.target)
      if (t && (t as HTMLElement).matches(':focus-visible')) show(t)
    }

    document.addEventListener('pointerover', onOver)
    document.addEventListener('pointerdown', hide, true)
    document.addEventListener('focusin', onFocusIn)
    document.addEventListener('focusout', hide)
    window.addEventListener('scroll', hide, true)
    return () => {
      document.removeEventListener('pointerover', onOver)
      document.removeEventListener('pointerdown', hide, true)
      document.removeEventListener('focusin', onFocusIn)
      document.removeEventListener('focusout', hide)
      window.removeEventListener('scroll', hide, true)
    }
  }, [])

  return <div ref={ref} className="tip" role="tooltip" popover="manual" />
}
