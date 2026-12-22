import { buttonClass, cx, iconButtonClass } from './classes'

/** Text button. Pass `icon` (a lucide component) for a leading icon. */
export function Button({ variant = 'secondary', size = 'md', icon, className, children, type = 'button', ...props }) {
  const Icon = icon
  return (
    <button type={type} className={cx(buttonClass({ variant, size }), className)} {...props}>
      {Icon && <Icon aria-hidden="true" className="size-4 shrink-0" strokeWidth={2} />}
      {children}
    </button>
  )
}

/** Square button with only an icon; `label` is required and becomes its accessible name. */
export function IconButton({ icon, label, variant = 'ghost', size = 'md', className, type = 'button', ...props }) {
  const Icon = icon
  return (
    <button
      type={type}
      aria-label={label}
      title={label}
      className={cx(iconButtonClass({ variant, size }), className)}
      {...props}
    >
      <Icon aria-hidden="true" className="size-4" strokeWidth={2} />
    </button>
  )
}
