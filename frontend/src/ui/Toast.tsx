import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { CircleCheck, CircleX, Info, TriangleAlert, X } from 'lucide-react'
import { Icon } from './icons'

export type Tone = 'success' | 'error' | 'warning' | 'info'

interface Message {
  id: number
  text: string
  tone: Tone
}

const STAY_MS = 2800
const EXIT_MS = 200

let current: Message | null = null
let seq = 0
const listeners = new Set<() => void>()
const emit = () => listeners.forEach((fn) => fn())
const subscribe = (fn: () => void) => {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

/** One toast at a time: a new message replaces the current one; empty text dismisses it. */
export function showMessage(text: string, tone: Tone = 'info') {
  current = text ? { id: ++seq, text, tone } : null
  emit()
}

const ICONS = { success: CircleCheck, error: CircleX, warning: TriangleAlert, info: Info }

export function ToastHost() {
  const message = useSyncExternalStore(subscribe, () => current)
  const [leaving, setLeaving] = useState(false)
  const hostRef = useRef<HTMLDivElement>(null)
  const id = message?.id

  useEffect(() => {
    if (id === undefined) return
    setLeaving(false)
    const out = setTimeout(() => setLeaving(true), STAY_MS)
    const remove = setTimeout(() => {
      if (current?.id === id) {
        current = null
        emit()
      }
    }, STAY_MS + EXIT_MS)
    return () => {
      clearTimeout(out)
      clearTimeout(remove)
    }
  }, [id])

  // Raise into the top layer on every show so the toast sits above an open dialog.
  useLayoutEffect(() => {
    const host = hostRef.current
    if (!host) return
    try {
      host.hidePopover()
    } catch {
      /* not showing */
    }
    if (id !== undefined) {
      try {
        host.showPopover()
      } catch {
        /* popover API unavailable */
      }
    }
  }, [id])

  // A modal dialog makes everything outside it inert, so the host moves inside it while it is open.
  const modal = document.querySelector<HTMLElement>('dialog.dlg[open]')
  const Glyph = message ? ICONS[message.tone] : Info

  const host = (
    <div ref={hostRef} className={`toasts${message ? '' : ' hidden'}`} aria-live="polite" popover="manual">
      {message && (
        <div key={message.id} className={`toast${leaving ? ' out' : ''}`} role="status" data-tone={message.tone}>
          <span className="toast-ico">
            <Icon as={Glyph} size={18} />
          </span>
          <span className="toast-text">{message.text}</span>
          <button
            type="button"
            className="toast-x"
            aria-label="Close message"
            onClick={() => {
              current = null
              emit()
            }}
          >
            <Icon as={X} size={14} />
          </button>
        </div>
      )}
    </div>
  )

  return modal ? createPortal(host, modal) : host
}
