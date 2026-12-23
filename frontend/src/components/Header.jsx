import { Lightbulb, Lock, LockOpen, Thermometer } from 'lucide-react'
import styles from './Header.module.css'

/** The bar at the top of a computer's screen. A phone has none: Alfred's menu floats there. */
export default function Header({ menu, navigation, summary }) {
  return (
    <header className={styles.header}>
      {menu}
      <h1 className={styles.title}>Alfred</h1>
      {navigation}
      {summary && (
        <div className={styles.summary}>
          <span className={summary.isLit ? styles.lit : ''}><Lightbulb size={15} aria-hidden="true" /> <span>{summary.lights}</span></span>
          {summary.doors && (
            <span className={summary.isOpen ? styles.open : styles.safe}>
              {summary.isOpen ? <LockOpen size={15} aria-hidden="true" /> : <Lock size={15} aria-hidden="true" />} <span>{summary.doors}</span>
            </span>
          )}
          {summary.warmth && <span><Thermometer size={15} aria-hidden="true" /> <span>{summary.warmth}</span></span>}
        </div>
      )}
    </header>
  )
}
