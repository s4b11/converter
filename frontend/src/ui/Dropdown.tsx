import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
  type Ref,
} from 'react'
import { createPortal } from 'react-dom'
import { Check } from 'lucide-react'
import { Icon } from './icons'

export interface MenuItem {
  value: string
  label: string
  hint?: string
  dot?: string
  icon?: ReactNode
  danger?: boolean
  disabled?: boolean
}

export interface TriggerProps {
  ref: Ref<any>
  onClick: () => void
  onKeyDown: (e: ReactKeyboardEvent) => void
  'aria-haspopup': 'menu'
  'aria-expanded': boolean
}

interface Props {
  items: MenuItem[]
  value?: string
  label: string
  align?: 'start' | 'end'
  onSelect: (value: string) => void
  children: (trigger: TriggerProps, open: boolean) => ReactNode
}

const GAP = 6
const MARGIN = 12
const MAX_HEIGHT = 340

// Only one floating layer is open at a time.
let active: { close: () => void } | null = null

export function Dropdown({ items, value, label, align = 'start', onSelect, children }: Props) {
  const triggerRef = useRef<HTMLElement | null>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState<{ left: number; top: number; maxHeight?: number } | null>(null)
  const handle = useRef({ close: () => {} })

  const closeMenu = useCallback((restoreFocus = false) => {
    setOpen(false)
    setPos(null)
    if (active === handle.current) active = null
    if (restoreFocus) triggerRef.current?.focus()
  }, [])
  useEffect(() => {
    handle.current.close = () => closeMenu(false)
  }, [closeMenu])

  const openMenu = () => {
    if (active && active !== handle.current) active.close()
    active = handle.current
    setOpen(true)
  }

  useEffect(
    () => () => {
      if (active === handle.current) active = null
    },
    [],
  )

  const place = useCallback(() => {
    const trigger = triggerRef.current
    const menu = menuRef.current
    if (!trigger || !menu) return
    const r = trigger.getBoundingClientRect()
    const width = menu.offsetWidth
    const height = Math.min(menu.scrollHeight, MAX_HEIGHT)
    const vw = window.innerWidth
    const vh = window.innerHeight

    let left = align === 'end' ? r.right - width : r.left
    left = Math.max(MARGIN, Math.min(left, vw - width - MARGIN))

    let top = r.bottom + GAP
    let maxHeight: number | undefined
    if (top + height > vh - MARGIN) {
      if (r.top - GAP - height >= MARGIN) {
        top = r.top - GAP - height
      } else {
        const below = vh - MARGIN - top
        const above = r.top - GAP - MARGIN
        if (above > below) {
          maxHeight = above
          top = r.top - GAP - Math.min(height, above)
        } else {
          maxHeight = below
        }
      }
    }
    setPos({ left, top, maxHeight })
  }, [align])

  useLayoutEffect(() => {
    if (open) place()
  }, [open, place, items.length])

  useEffect(() => {
    if (!open) return
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node
      if (menuRef.current?.contains(target) || triggerRef.current?.contains(target)) return
      closeMenu(false)
    }
    const reposition = () => place()
    const onResize = () => closeMenu(false)
    document.addEventListener('pointerdown', onPointerDown, true)
    window.addEventListener('scroll', reposition, true)
    window.addEventListener('resize', onResize)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true)
      window.removeEventListener('scroll', reposition, true)
      window.removeEventListener('resize', onResize)
    }
  }, [open, place, closeMenu])

  const ready = open && pos !== null
  useEffect(() => {
    if (!ready) return
    const menu = menuRef.current
    const target =
      menu?.querySelector<HTMLElement>('[aria-checked="true"]') ??
      menu?.querySelector<HTMLElement>('[role^="menuitem"]:not([aria-disabled="true"])')
    target?.focus()
  }, [ready])

  const onMenuKeyDown = (e: ReactKeyboardEvent) => {
    const menu = menuRef.current
    if (!menu) return
    const els = Array.from(menu.querySelectorAll<HTMLElement>('[role^="menuitem"]:not([aria-disabled="true"])'))
    const index = els.indexOf(document.activeElement as HTMLElement)
    const go = (i: number) => {
      e.preventDefault()
      els[(i + els.length) % els.length]?.focus()
    }
    if (e.key === 'ArrowDown') go(index + 1)
    else if (e.key === 'ArrowUp') go(index < 0 ? els.length - 1 : index - 1)
    else if (e.key === 'Home') go(0)
    else if (e.key === 'End') go(els.length - 1)
    else if (e.key === 'Escape') {
      e.preventDefault()
      e.stopPropagation()
      closeMenu(true)
    } else if (e.key === 'Tab') closeMenu(false)
  }

  const trigger: TriggerProps = {
    ref: triggerRef,
    onClick: () => (open ? closeMenu(false) : openMenu()),
    onKeyDown: (e) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault()
        if (!open) openMenu()
      }
    },
    'aria-haspopup': 'menu',
    'aria-expanded': open,
  }

  const choosing = value !== undefined

  return (
    <>
      {children(trigger, open)}
      {open &&
        createPortal(
          <div
            ref={menuRef}
            className="menu"
            role="menu"
            aria-label={label}
            onKeyDown={onMenuKeyDown}
            style={{
              left: pos?.left ?? 0,
              top: pos?.top ?? 0,
              maxHeight: pos?.maxHeight ?? MAX_HEIGHT,
              visibility: pos ? 'visible' : 'hidden',
            }}
          >
            {items.map((item) => {
              const checked = choosing && item.value === value
              return (
                <button
                  key={item.value}
                  type="button"
                  role={choosing ? 'menuitemradio' : 'menuitem'}
                  aria-checked={choosing ? checked : undefined}
                  aria-disabled={item.disabled || undefined}
                  className={`menu-item${item.danger ? ' danger' : ''}`}
                  onClick={() => {
                    if (item.disabled) return
                    onSelect(item.value)
                    closeMenu(true)
                  }}
                >
                  {item.dot && <span className={`dot t-${item.dot}`} aria-hidden="true" />}
                  {item.icon}
                  <span className="mi-label">{item.label}</span>
                  {item.hint && <span className="mi-hint">{item.hint}</span>}
                  {checked && (
                    <span className="mi-check">
                      <Icon as={Check} size={16} sw={2} />
                    </span>
                  )}
                </button>
              )
            })}
          </div>,
          document.body,
        )}
    </>
  )
}
