import { stateText } from '../hooks/deviceControls'
import styles from './HomeView.module.css'

const BY = { automation: 'Automation', script: 'Script', scene: 'Scene', device: 'Set off by' }

function who({ by, who: name }) {
  if (by === 'person') return name || 'Someone in Home Assistant'
  if (by === 'unknown') return 'At the device itself, or another app'
  return `${BY[by]}: ${name}`
}

function when(iso) {
  const date = new Date(iso)
  const time = date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
  if (date.toDateString() === new Date().toDateString()) return time
  return `${date.toLocaleDateString(undefined, { weekday: 'short' })} ${time}`
}

/** What changed in the home, and who or what did it. */
export default function Activity({ changes }) {
  return (
    <section>
      <h2 className={styles.heading}>What just happened</h2>
      {changes?.length === 0 && <p className={styles.note}>Nothing in the last 24 hours.</p>}
      <ul className={styles.changes}>
        {changes?.map(change => (
          <li key={`${change.at}${change.id}`}>
            <time dateTime={change.at}>{when(change.at)}</time>
            <span>
              {change.name}: {stateText({ kind: change.id.split('.')[0], state: change.state, level: null, temperature: null, target: null }).toLowerCase()}
              <span className={styles.who}>{who(change)}</span>
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}
