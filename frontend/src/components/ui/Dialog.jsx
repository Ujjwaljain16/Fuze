import { useEffect, useRef, useState } from 'react'
import { Button } from './Button'
import { cx } from './classes'

/**
 * Modal dialog on the native <dialog> element, which traps focus, closes on Escape and
 * returns focus to whatever opened it.
 */
export function Dialog({ open, ...props }) {
  return open ? <OpenDialog {...props} /> : null
}

function OpenDialog({ onClose, title, children, actions, labelledBy = 'dialog-title', size = 'sm' }) {
  const ref = useRef(null)
  const [opener] = useState(() => document.activeElement)

  useEffect(() => {
    const dialog = ref.current
    if (!dialog.open) {
      if (typeof dialog.showModal === 'function') dialog.showModal()
      else dialog.setAttribute('open', '')
    }
    // The element is gone by the time this runs, so the browser doesn't give focus back by itself.
    return () => opener?.focus?.()
  }, [opener])

  return (
    <dialog
      ref={ref}
      aria-labelledby={labelledBy}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onClick={(e) => {
        // A click on the backdrop lands on the dialog element itself.
        if (e.target === ref.current) onClose()
      }}
      className={cx(
        'm-auto max-h-[calc(100dvh-32px)] overflow-y-auto rounded-lg border border-rule bg-field p-0 text-ink shadow-float backdrop:bg-black/40',
        size === 'md' ? 'w-[min(560px,calc(100vw-32px))]' : 'w-[min(440px,calc(100vw-32px))]',
      )}
    >
      <div className="p-6">
        <h2 id={labelledBy} className="text-title font-semibold">{title}</h2>
        <div className="mt-2 text-body text-muted">{children}</div>
        <div className="mt-6 flex flex-wrap justify-end gap-2">{actions}</div>
      </div>
    </dialog>
  )
}

/** Asks before an action that can't be undone. */
export function ConfirmDialog({ open, title, children, confirmLabel, onConfirm, onCancel, busy = false }) {
  return (
    <Dialog
      open={open}
      onClose={busy ? () => {} : onCancel}
      title={title}
      actions={(
        <>
          <Button onClick={onCancel} disabled={busy} autoFocus>Cancel</Button>
          <Button variant="danger" onClick={onConfirm} disabled={busy}>{busy ? 'Deleting…' : confirmLabel}</Button>
        </>
      )}
    >
      {children}
    </Dialog>
  )
}
