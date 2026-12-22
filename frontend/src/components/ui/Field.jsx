import { X, ChevronDown } from 'lucide-react'
import { cx, focusRing } from './classes'

const box =
  'h-9 w-full rounded-md border border-rule-strong bg-field text-body text-ink placeholder:text-faint ' +
  'focus-visible:border-accent ' + focusRing

/** Text input with an optional leading icon and an optional clear button. */
export function TextField({ icon, onClear, clearLabel = 'Clear', className, inputClassName, value, ...props }) {
  const Icon = icon
  const showClear = onClear && value
  return (
    <div className={cx('relative', className)}>
      {Icon && (
        <Icon aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
      )}
      <input
        value={value}
        className={cx(box, Icon ? 'pl-9' : 'pl-3', showClear ? 'pr-9' : 'pr-3', inputClassName)}
        {...props}
      />
      {showClear && (
        <button
          type="button"
          onClick={onClear}
          aria-label={clearLabel}
          title={clearLabel}
          className={cx('absolute right-1 top-1/2 grid size-7 -translate-y-1/2 place-items-center rounded-sm text-faint hover:text-ink', focusRing)}
        >
          <X aria-hidden="true" className="size-4" />
        </button>
      )}
    </div>
  )
}

/** Multi-line text input, styled to match the text field. */
export function TextAreaField({ className, ...props }) {
  return (
    <textarea
      className={cx(
        'block w-full resize-y rounded-md border border-rule-strong bg-field px-3 py-2 text-body text-ink placeholder:text-faint focus-visible:border-accent',
        focusRing,
        className,
      )}
      {...props}
    />
  )
}

/** A label above its control, with an optional hint below. */
export function FormField({ label, htmlFor, hint, optional, children, className }) {
  return (
    <div className={className}>
      <label htmlFor={htmlFor} className="block text-small font-medium text-ink">
        {label}
        {optional && <span className="font-normal text-faint"> (optional)</span>}
      </label>
      <div className="mt-1.5">{children}</div>
      {hint && <p className="mt-1 text-meta text-faint">{hint}</p>}
    </div>
  )
}

/** Native select, styled to match the text field. */
export function SelectField({ className, children, ...props }) {
  return (
    <div className={cx('relative', className)}>
      <select className={cx(box, 'appearance-none pl-3 pr-8')} {...props}>
        {children}
      </select>
      <ChevronDown aria-hidden="true" className="pointer-events-none absolute right-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
    </div>
  )
}

/** A small set of mutually exclusive options shown side by side (a radio group). */
export function Segmented({ label, options, value, onChange, className }) {
  return (
    <div role="radiogroup" aria-label={label} className={cx('inline-flex h-9 rounded-md border border-rule-strong bg-field p-0.5', className)}>
      {options.map((option) => {
        const selected = option.value === value
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={selected}
            onClick={() => onChange(option.value)}
            className={cx(
              'flex-1 rounded-[4px] px-3 text-body whitespace-nowrap',
              selected ? 'bg-accent-wash font-medium text-accent' : 'text-muted hover:text-ink',
              focusRing,
            )}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )
}
