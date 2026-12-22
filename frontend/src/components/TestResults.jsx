import { CircleCheck, CircleX, CircleAlert } from 'lucide-react'
import styles from './TestResults.module.css'

function formatOffset(seconds) {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const parts = [h && `${h}h`, m && `${m}m`, seconds % 60 && `${seconds % 60}s`].filter(Boolean)
  return parts.length ? `+${parts.join(' ')}` : 'Start'
}

/** Results of one simulated test run: a card per scenario, with what happened when. */
export default function TestResults({ title, results }) {
  const passed = results.filter(r => r.passed).length
  return (
    <div className={styles.container}>
      <p className={styles.heading}>
        <strong>{title}</strong>: {passed} of {results.length} passed, simulated on Home Assistant {results[0].ha_version}
      </p>
      {results.map((r, i) => (
        <details key={i} className={styles.card} open={!r.passed}>
          <summary className={styles.summary}>
            {r.passed && <CircleCheck size={15} className={styles.passed} aria-label="Passed" />}
            {!r.passed && !r.error && <CircleX size={15} className={styles.failed} aria-label="Failed" />}
            {r.error && <CircleAlert size={15} className={styles.error} aria-label="Could not run" />}
            <span>{r.name}</span>
          </summary>
          {r.error && <p className={styles.problem}>Could not run: {r.error}</p>}
          {r.problems.map((p, n) => <p key={n} className={styles.problem}>{p}</p>)}
          <ol className={styles.events}>
            {r.events.map((e, n) => (
              <li key={n} className={styles[e.kind]}>
                <span className={styles.time}>{formatOffset(e.at)}</span>
                <span>{e.text}</span>
              </li>
            ))}
          </ol>
          {r.events.length === 0 && !r.error && <p className={styles.empty}>Nothing happened.</p>}
        </details>
      ))}
    </div>
  )
}
