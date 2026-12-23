import { useEffect, useState } from 'react'
import { phrasesFor } from '../hooks/workingPhrases'
import styles from './WorkingLine.module.css'

const PHRASE_MS = 4000

/** What Alfred is doing right now, with bouncing dots. Give it a key so that new work starts afresh. */
export default function WorkingLine({ working }) {
  const phrases = phrasesFor(working)
  const [turn, setTurn] = useState(0)

  useEffect(() => {
    if (phrases.length < 2) return
    const id = setInterval(() => setTurn(t => t + 1), PHRASE_MS)
    return () => clearInterval(id)
  }, [phrases.length])

  const phrase = phrases[turn % phrases.length]
  return (
    // Screen readers hear one steady message instead of every phrase
    <div className={styles.line} role="status" aria-label="Alfred is working on it">
      <span key={phrase} className={styles.phrase} aria-hidden="true">{phrase}</span>
      <span className={styles.dots} aria-hidden="true">
        <span className={styles.dot} />
        <span className={styles.dot} />
        <span className={styles.dot} />
      </span>
    </div>
  )
}
