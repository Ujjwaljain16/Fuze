import { useEffect, useId, useRef, useState } from 'react'
import { MoreHorizontal } from 'lucide-react'
import { IconButton } from './Button'
import { cx, focusRing } from './classes'

/**
 * A ⋯ button that opens a short list of actions. Arrow keys move between items, Escape closes and
 * returns focus to the button, a click outside closes.
 * items: [{ label, icon, onSelect, danger, disabled }]
 */
export function Menu({ label, items, align = 'end', size = 'md', className }) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef(null)
  const buttonRef = useRef(null)
  const listRef = useRef(null)
  const id = useId()

  useEffect(() => {
    if (!open) return
    const first = listRef.current?.querySelector('[role="menuitem"]:not(:disabled)')
    first?.focus()
    const onPointer = (e) => {
      if (!rootRef.current?.contains(e.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', onPointer)
    return () => document.removeEventListener('pointerdown', onPointer)
  }, [open])

  const close = (refocus = true) => {
    setOpen(false)
    if (refocus) buttonRef.current?.focus()
  }

  const onKeyDown = (e) => {
    const options = [...(listRef.current?.querySelectorAll('[role="menuitem"]:not(:disabled)') || [])]
    const at = options.indexOf(document.activeElement)
    if (e.key === 'Escape') {
      e.preventDefault()
      close()
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const step = e.key === 'ArrowDown' ? 1 : -1
      options[(at + step + options.length) % options.length]?.focus()
    } else if (e.key === 'Tab') {
      close(false)
    }
  }

  return (
    <div ref={rootRef} className={cx('relative', className)}>
      <IconButton
        ref={buttonRef}
        icon={MoreHorizontal}
        label={label}
        size={size}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((v) => !v)}
      />
      {open && (
        <div
          ref={listRef}
          id={id}
          role="menu"
          aria-label={label}
          onKeyDown={onKeyDown}
          className={cx(
            'absolute top-full z-20 mt-1 min-w-44 rounded-lg border border-rule bg-field p-1 shadow-float',
            align === 'end' ? 'right-0' : 'left-0',
          )}
        >
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              disabled={item.disabled}
              onClick={() => {
                close(false)
                item.onSelect()
              }}
              className={cx(
                'flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-body whitespace-nowrap hover:bg-rail disabled:cursor-not-allowed disabled:opacity-50',
                item.danger ? 'text-danger' : 'text-ink',
                focusRing,
              )}
            >
              {item.icon && <item.icon aria-hidden="true" className="size-4 shrink-0" />}
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
