import { useMemo, useState } from 'react'
import { ChevronsUpDown } from 'lucide-react'
import { foldUnchanged, markEdits } from '../hooks/diffRows'
import styles from './DraftDiff.module.css'

const SIGNS = { added: '+', removed: '−', same: '' }

function Line({ row }) {
  return (
    <div className={`${styles.line} ${styles[row.type]}`}>
      <span className={styles.number}>{row.old}</span>
      <span className={styles.number}>{row.new}</span>
      <span className={styles.sign}>{SIGNS[row.type]}</span>
      <span className={styles.text}>
        {row.parts ? <>{row.parts[0]}<mark>{row.parts[1]}</mark>{row.parts[2]}</> : row.text}
      </span>
    </div>
  )
}

function Fold({ rows }) {
  const [isOpen, setIsOpen] = useState(false)
  if (isOpen) return rows.map(row => <Line key={row.new} row={row} />)
  return (
    <button className={styles.fold} onClick={() => setIsOpen(true)}>
      <ChevronsUpDown size={12} /> Show {rows.length} unchanged line{rows.length !== 1 ? 's' : ''}
    </button>
  )
}

/** What the draft changes compared with Home Assistant, laid out like a GitHub diff. */
export default function DraftDiff({ diff }) {
  const parts = useMemo(() => foldUnchanged(markEdits(diff?.rows ?? [])), [diff])

  if (!diff) return <p className={styles.note}>Comparing with Home Assistant…</p>
  if (diff.error) return <p className={`${styles.note} ${styles.error}`}>{diff.error}</p>
  if (!diff.added && !diff.removed) {
    return <p className={styles.note}>No changes. This is the same as what Home Assistant has now.</p>
  }
  return (
    <div className={styles.diff} role="region" aria-label="Changes" tabIndex={0}>
      {parts.map(({ folded, rows }) => folded
        ? <Fold key={`fold-${rows[0].new}`} rows={rows} />
        : rows.map(row => <Line key={`${row.old}-${row.new}`} row={row} />)
      )}
    </div>
  )
}
