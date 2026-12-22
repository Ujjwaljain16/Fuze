import { cx } from './classes'

/** A list separated by hairlines, with no boxes around the rows. */
export function List({ className, children, ...props }) {
  return (
    <ul className={cx('border-t border-rule', className)} {...props}>
      {children}
    </ul>
  )
}

/** One row of a List. Lays nothing out itself; the page decides the columns. */
export function ListRow({ className, children, ...props }) {
  return (
    <li className={cx('group/row border-b border-rule hover:bg-rail/60 focus-within:bg-rail/60', className)} {...props}>
      {children}
    </li>
  )
}
