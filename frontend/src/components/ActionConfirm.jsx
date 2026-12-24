import { ShieldAlert } from 'lucide-react'
import when from '../hooks/when'
import styles from './ActionConfirm.module.css'

// `byVoiceAt`: when a voice asked for it, in seconds. It may have been someone else with their phone.
// Asks before a device action that could open up the home, or a repair. Saying "yes" works too.
export default function ActionConfirm({ actions, byVoiceAt, onAnswer }) {
  return (
    <div className={styles.card} role="group" aria-label="Confirm action">
      <ShieldAlert size={18} className={styles.icon} />
      <ul className={styles.list}>
        {actions.map((text, i) => <li key={i}>{text}</li>)}
        {byVoiceAt && <li className={styles.note}>Asked by voice at {when(byVoiceAt * 1000)}</li>}
      </ul>
      <div className={styles.buttons}>
        <button type="button" className={styles.cancel} onClick={() => onAnswer(false)}>Cancel</button>
        <button type="button" className={styles.confirm} onClick={() => onAnswer(true)}>Confirm</button>
      </div>
    </div>
  )
}
