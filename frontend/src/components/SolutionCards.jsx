import { useEffect, useRef, useState } from 'react'
import { ArrowUp, Check, Search } from 'lucide-react'
import { solutionOptions, somethingElse } from '../hooks/solutionOptions'
import useMediaQuery, { TOUCH_QUERY } from '../hooks/useMediaQuery'
import styles from './SolutionCards.module.css'

/** Whether someone is in the middle of writing something. */
function isWriting() {
  const focused = document.activeElement
  return !!focused?.matches('input, textarea') && !!focused.value
}

/**
 * The cause Claude found and the fixes to pick from, recommended one first, with a field for
 * something else. A tap picks one, and so do its number, or the arrow keys and Enter. Nothing is
 * written until the user confirms the draft that follows.
 */
export default function SolutionCards({ id, problem, solutions, together, picked, onPick, isOld, disabled }) {
  const options = solutionOptions(solutions, together)
  const [other, setOther] = useState('')
  const listRef = useRef(null)
  const isTouch = useMediaQuery(TOUCH_QUERY)
  const isOff = disabled || isOld
  const canFocus = !isOff && !isTouch && picked === undefined

  // Ready for the keys as soon as the reply ends. The message box takes the focus then too, so go after it.
  useEffect(() => {
    if (!canFocus) return
    const timer = setTimeout(() => {
      if (!isWriting()) listRef.current?.querySelector('button')?.focus({ preventScroll: true })
    })
    return () => clearTimeout(timer)
  }, [canFocus])

  const pick = (index) => onPick(id, index, options[index])

  const sendOther = (e) => {
    e.preventDefault()
    if (!other.trim() || isOff) return
    onPick(id, options.length, { says: somethingElse(other.trim()) })
    setOther('')
  }

  const onKeyDown = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || isOff) return
    const rows = [...listRef.current.querySelectorAll('[data-option]')]
    const isInField = e.target.matches('input')
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]
    if (step) {
      e.preventDefault()
      rows[(rows.indexOf(e.target) + step + rows.length) % rows.length]?.focus()
    } else if (!isInField && rows[e.key - 1]) {
      e.preventDefault()
      if (options[e.key - 1]) pick(e.key - 1)
      else rows[e.key - 1].focus()
    } else if (!isInField && e.key.length === 1 && e.key !== ' ') {
      rows.at(-1).focus() // they started writing, and the letter lands in the field
    }
  }

  const mark = (index) => (
    <span className={styles.number}>{picked === index ? <Check size={14} aria-label="Picked" /> : index + 1}</span>
  )

  return (
    <div className={styles.container}>
      <p className={styles.problem}>
        <Search size={14} className={styles.problemIcon} />
        <span>{problem}</span>
      </p>
      <div className={styles.options} role="group" aria-label="Pick what to do" ref={listRef} onKeyDown={onKeyDown}>
        {options.map((option, i) => (
          <button
            key={i}
            type="button"
            data-option
            className={`${styles.option} ${picked === i ? styles.picked : ''}`}
            disabled={isOff}
            onClick={() => pick(i)}
          >
            {mark(i)}
            <span className={styles.body}>
              <span className={styles.titleRow}>
                <span className={styles.title}>{option.title}</span>
                {i === 0 && <span className={styles.badge}>Recommended</span>}
              </span>
              <span className={styles.text}>{option.description}</span>
              {option.tradeoff && <span className={styles.note}>Trade-off: {option.tradeoff}</span>}
              <span className={styles.next}>{option.next}</span>
            </span>
          </button>
        ))}
        <form className={`${styles.option} ${styles.other} ${picked === options.length ? styles.picked : ''}`} onSubmit={sendOther}>
          {mark(options.length)}
          <input
            data-option
            className={styles.field}
            value={other}
            onChange={(e) => setOther(e.target.value)}
            placeholder="Something else…"
            aria-label="Something else"
            enterKeyHint="send"
            disabled={isOff}
          />
          {other.trim() && (
            <button type="submit" className={styles.send} disabled={isOff} aria-label="Send"><ArrowUp size={16} /></button>
          )}
        </form>
      </div>
    </div>
  )
}
