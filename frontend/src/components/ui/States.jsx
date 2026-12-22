import { cx } from './classes'

/** What to show when a list has nothing in it: what happened and what to do next. */
export function EmptyState({ title, children, actions, className }) {
  return (
    <div className={cx('max-w-[60ch] py-10', className)}>
      <h2 className="text-title font-semibold text-ink">{title}</h2>
      {children && <div className="mt-1 text-body text-muted">{children}</div>}
      {actions && <div className="mt-4 flex flex-wrap gap-2">{actions}</div>}
    </div>
  )
}

/** A grey placeholder block for content that is loading. */
export function Skeleton({ className }) {
  return <span aria-hidden="true" className={cx('block rounded-sm bg-skeleton', className)} />
}

// Fixed widths so the placeholder rows look like a list of titles rather than identical bars.
const TITLE_WIDTHS = ['w-3/5', 'w-2/5', 'w-2/3', 'w-1/3', 'w-1/2', 'w-3/5', 'w-2/5', 'w-1/2', 'w-1/2', 'w-1/3']
const META_WIDTHS = ['w-1/4', 'w-1/5', 'w-1/3', 'w-1/6', 'w-1/4', 'w-1/5', 'w-1/6', 'w-1/4', 'w-1/5', 'w-1/6']

/** Placeholder rows shaped like a two-line list. */
export function SkeletonRows({ count = 10, label = 'Loading' }) {
  return (
    <div role="status" aria-label={label}>
      <ul className="border-t border-rule">
        {Array.from({ length: count }, (_, i) => (
          <li key={i} className="flex h-[55px] flex-col justify-center gap-2 border-b border-rule px-2">
            <Skeleton className={cx('h-3.5', TITLE_WIDTHS[i % 10])} />
            <Skeleton className={cx('h-2.5', META_WIDTHS[i % 10])} />
          </li>
        ))}
      </ul>
    </div>
  )
}
