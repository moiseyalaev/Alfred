import { ChevronLeft, ChevronRight } from 'lucide-react'
import styles from './WorkshopView.module.css'

const PER_PAGE = 10

/**
 * A closed heading with a count, and pages inside. The caller keeps `shown`, { isOpen, page },
 * because on a phone this list goes away while someone looks at one of its items.
 */
export default function PagedList({ title, items, shown = {}, onShow, children }) {
  const last = Math.ceil(items.length / PER_PAGE) - 1
  const page = Math.min(shown.page ?? 0, last)  // the list can get shorter in the meantime
  const first = page * PER_PAGE
  const turn = to => onShow({ isOpen: true, page: to })
  return (
    <details className={styles.section} open={shown.isOpen ?? false} onToggle={e => onShow({ page, isOpen: e.currentTarget.open })}>
      <summary>{title} ({items.length})</summary>
      {children(items.slice(first, first + PER_PAGE))}
      {last > 0 && (
        <nav className={styles.pages} aria-label={title}>
          <button type="button" className={styles.link} aria-label="Previous page" disabled={page === 0} onClick={() => turn(page - 1)}><ChevronLeft size={18} aria-hidden="true" /></button>
          <span aria-live="polite">{first + 1} to {Math.min(first + PER_PAGE, items.length)} of {items.length}</span>
          <button type="button" className={styles.link} aria-label="Next page" disabled={page === last} onClick={() => turn(page + 1)}><ChevronRight size={18} aria-hidden="true" /></button>
        </nav>
      )}
    </details>
  )
}
