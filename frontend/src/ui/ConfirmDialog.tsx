import { useEffect, useId, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { Icon } from './icons'

interface Props {
  open: boolean
  title: string
  description: string
  cancelLabel: string
  confirmLabel: string
  onConfirm: () => void
  onClose: () => void
}

const CLOSE_MS = 170

/** Destructive confirmation dialog with safe cancel label and danger submit. */
export function ConfirmDialog({ open, title, description, cancelLabel, confirmLabel, onConfirm, onClose }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const [closing, setClosing] = useState(false)
  const titleId = useId()
  const descId = useId()

  useEffect(() => {
    const dialog = ref.current
    if (open && dialog && !dialog.open) {
      setClosing(false)
      dialog.showModal()
      dialog.querySelector<HTMLElement>('[data-submit]')?.focus()
    }
  }, [open])

  const close = (after?: () => void) => {
    if (closing) return
    setClosing(true)
    setTimeout(() => {
      ref.current?.close()
      setClosing(false)
      onClose()
      after?.()
    }, CLOSE_MS)
  }

  return (
    <dialog
      ref={ref}
      className={`dlg${closing ? ' closing' : ''}`}
      aria-labelledby={titleId}
      aria-describedby={descId}
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
      onKeyDown={(e) => {
        // Explicit Escape handling so the exit animation also plays where the browser sends no cancel event.
        if (e.key === 'Escape') {
          e.preventDefault()
          close()
        }
      }}
      onClick={(e) => {
        if (e.target === ref.current) close()
      }}
    >
      <form
        className="dlg-card"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          close(onConfirm)
        }}
      >
        <div className="dlg-head">
          <div>
            <h2 id={titleId}>{title}</h2>
            <p id={descId} className="dlg-desc">
              {description}
            </p>
          </div>
          <button type="button" className="icon-btn" aria-label="Close" data-tip="Close" onClick={() => close()}>
            <Icon as={X} />
          </button>
        </div>
        <div className="dlg-foot">
          <button type="button" className="btn secondary" onClick={() => close()}>
            {cancelLabel}
          </button>
          <button type="submit" className="btn danger" data-submit>
            {confirmLabel}
          </button>
        </div>
      </form>
    </dialog>
  )
}
