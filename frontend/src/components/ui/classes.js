export const cx = (...parts) => parts.filter(Boolean).join(' ')

export const focusRing =
  'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent'

const base =
  'inline-flex items-center justify-center gap-2 rounded-md font-medium whitespace-nowrap select-none ' +
  'motion-safe:transition-colors motion-safe:duration-150 disabled:cursor-not-allowed disabled:opacity-50 ' +
  focusRing

const variants = {
  primary: 'bg-accent text-on-accent hover:bg-accent-hover',
  secondary: 'border border-rule-strong bg-field text-ink hover:bg-rail',
  ghost: 'text-muted hover:bg-rail hover:text-ink',
  danger: 'bg-danger text-field hover:opacity-90',
}

const sizes = {
  md: 'h-9 px-4 text-body',
  sm: 'h-8 px-3 text-small',
}

export const buttonClass = ({ variant = 'secondary', size = 'md' } = {}) => cx(base, variants[variant], sizes[size])

export const iconButtonClass = ({ variant = 'ghost', size = 'md' } = {}) =>
  cx(base, variants[variant], size === 'sm' ? 'size-8' : 'size-9')
