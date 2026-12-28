import { useState, useEffect, useRef, useMemo } from 'react'
import { hasModifier, isComposing } from '../hooks/textKeys'
import KindIcon from './KindIcon'
import styles from './SlashPicker.module.css'

/**
 * Popover that lists editable automations, scripts and scenes, filterable by query.
 *
 * Props:
 * - items: [{ id, name, kind, last_modified }]
 * - query: string — text after "/edit " in the input (or whole text if just "/")
 * - onPick(item): called when user selects an item (Enter or click)
 * - onClose(): called when user dismisses (Esc or click outside)
 * - inputRef: the text box it belongs to, where a click only places the caret or selects
 */
export default function SlashPicker({ items, query, onPick, onClose, inputRef }) {
  const [highlightIdx, setHighlightIdx] = useState(0)
  const containerRef = useRef(null)

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return items
    return items.filter(it =>
      it.name.toLowerCase().includes(q) || it.id.toLowerCase().includes(q)
    )
  }, [items, query])

  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { setHighlightIdx(0) }, [query])

  useEffect(() => {
    const onKey = (e) => {
      if (hasModifier(e) || isComposing(e)) return // selects or edits text, as in any text box
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        setHighlightIdx(i => Math.min(i + 1, filtered.length - 1))
      } else if (e.key === 'ArrowUp') {
        e.preventDefault()
        setHighlightIdx(i => Math.max(i - 1, 0))
      } else if (e.key === 'Enter') {
        e.preventDefault()
        if (filtered[highlightIdx]) onPick(filtered[highlightIdx])
      } else if (e.key === 'Escape') {
        e.preventDefault()
        onClose()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [filtered, highlightIdx, onPick, onClose])

  useEffect(() => {
    const onClick = (e) => {
      if (containerRef.current && !containerRef.current.contains(e.target) && !inputRef.current?.contains(e.target)) {
        onClose()
      }
    }
    document.addEventListener('mousedown', onClick)
    return () => document.removeEventListener('mousedown', onClick)
  }, [onClose, inputRef])

  if (filtered.length === 0) {
    return (
      <div className={styles.popover} ref={containerRef}>
        <div className={styles.empty}>
          {items.length === 0 ? 'No automations, scripts or scenes found.' : `No matches for "${query}".`}
        </div>
      </div>
    )
  }

  return (
    <div className={styles.popover} ref={containerRef}>
      {filtered.map((item, i) => (
        <button
          key={`${item.kind}-${item.id}`}
          type="button"
          className={`${styles.row} ${i === highlightIdx ? styles.highlighted : ''}`}
          onMouseEnter={() => setHighlightIdx(i)}
          onClick={() => onPick(item)}
        >
          <span className={styles.icon}>
            <KindIcon kind={item.kind} size={13} />
          </span>
          <span className={styles.name}>{item.name}</span>
          <span className={styles.badge}>{item.kind}</span>
        </button>
      ))}
    </div>
  )
}
