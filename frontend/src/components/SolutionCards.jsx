import { Search } from 'lucide-react'
import styles from './SolutionCards.module.css'

/**
 * The cause Claude found and the 2-3 fixes it suggests, recommended one first.
 * Picking one opens it as a draft; it is not written until the user confirms.
 */
export default function SolutionCards({ id, problem, solutions, onChoose, disabled }) {
  return (
    <div className={styles.container}>
      <p className={styles.problem}>
        <Search size={14} className={styles.problemIcon} />
        <span>{problem}</span>
      </p>
      {solutions.map((s, i) => (
        <div key={i} className={`${styles.card} ${i === 0 ? styles.recommended : ''}`}>
          <div className={styles.titleRow}>
            <span className={styles.title}>{i + 1}. {s.title}</span>
            {i === 0 && <span className={styles.badge}>Recommended</span>}
          </div>
          <p className={styles.text}>{s.description}</p>
          <p className={styles.tradeoff}>Trade-off: {s.tradeoff}</p>
          {s.yaml ? (
            <button className={styles.choose} disabled={disabled} onClick={() => onChoose(id, i + 1)}>
              Review this fix
            </button>
          ) : (
            <span className={styles.manual}>You do this one by hand</span>
          )}
        </div>
      ))}
    </div>
  )
}
