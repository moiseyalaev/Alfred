import { RefreshCw, Wrench } from 'lucide-react'
import SetupCard from './SetupCard'
import styles from './WorkshopView.module.css'

const REPAIRS = {
  reload_integration: 'Reconnect', enable_integration: 'Turn on', restart_home_assistant: 'Restart Home Assistant',
}

/** One integration, discovered device or suggested repair, and what can be done about it. */
export default function ConnectionDetail({ item, onRepair, onAsk, onDone }) {
  const { name, integration, status, details, form, repair, level } = item
  // Only the integration's own id goes into the message: a device can give itself any name
  const ask = () => onAsk(`Find out what is wrong with the ${integration} integration, and help me repair it.`)
  return (
    <>
      <div className={styles.titleRow}>
        <h2>{name}</h2>
        {repair && (
          <button type="button" className={styles.button} onClick={() => onRepair(repair)}>
            <RefreshCw size={15} aria-hidden="true" /> {REPAIRS[repair.action]}
          </button>
        )}
      </div>
      <p className={styles.description}>{status}</p>
      {details.length > 0 && <ul className={styles.details}>{details.map(d => <li key={d}>{d}</li>)}</ul>}
      {form && <SetupCard {...form} name={name} onDone={onDone} />}
      {level === 'problem' && (
        <button type="button" className={`${styles.button} ${styles.alone}`} onClick={ask}>
          <Wrench size={16} aria-hidden="true" /> Ask Alfred to look into it
        </button>
      )}
    </>
  )
}
