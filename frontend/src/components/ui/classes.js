export const cx = (...parts) => parts.filter(Boolean).join(' ')

export const focusRing =
  'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent'

const base =
  'inline-flex items-center justify-center gap-2 rounded-md font-medium whitespace-nowrap select-none ' +
  'motion-safe:transition-colors motion-safe:duration-150 disabled:cursor-not-allowed ' +
  focusRing

// A disabled button drops its fill and border, so it reads as unavailable next to an enabled one, not just paler.
const variants = {
  primary: 'bg-accent text-on-accent not-disabled:hover:bg-accent-hover disabled:bg-rail disabled:text-faint',
  secondary: 'border border-rule-strong bg-field text-ink not-disabled:hover:bg-rail disabled:border-transparent disabled:bg-transparent disabled:text-faint',
  ghost: 'text-muted not-disabled:hover:bg-rail not-disabled:hover:text-ink disabled:text-faint disabled:opacity-60',
  danger: 'bg-danger text-field not-disabled:hover:opacity-90 disabled:bg-rail disabled:text-faint',
}

const sizes = {
  md: 'h-9 px-4 text-body',
  sm: 'h-8 px-3 text-small',
}

export const buttonClass = ({ variant = 'secondary', size = 'md' } = {}) => cx(base, variants[variant], sizes[size])

export const iconButtonClass = ({ variant = 'ghost', size = 'md' } = {}) =>
  cx(base, variants[variant], size === 'sm' ? 'size-8' : 'size-9')
