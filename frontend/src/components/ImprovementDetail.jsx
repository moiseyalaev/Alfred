import { ThumbsDown, Wrench } from 'lucide-react'
import AlfredFace from './AlfredFace'
import { Steps } from './AutomationDetail'
import styles from './WorkshopView.module.css'

/** What could be better about one automation, and the way to a change. Only that button uses Claude. */
export default function ImprovementDetail({ item, automation, onAsk, onJudge }) {
  const { name, lines, ask, verdict } = item
  return (
    <>
      <div className={styles.titleRow}><h2>{name}</h2></div>
      {automation && <Steps steps={automation.steps} />}
      <div className={styles.verdict}>
        <span className={styles.face}><AlfredFace /></span>
        <div className={styles.findings}>{lines.map(line => <p key={line}>{line}</p>)}</div>
      </div>
      <div className={styles.verdict}>
        <button type="button" className={styles.primary} onClick={() => onAsk(ask)}>
          <Wrench size={16} aria-hidden="true" /> Suggest a change
        </button>
        <button type="button" className={verdict === 'bad' ? styles.primary : styles.button} aria-pressed={verdict === 'bad'}
          onClick={() => onJudge(verdict === 'bad' ? null : 'bad')}>
          <ThumbsDown size={16} aria-hidden="true" /> Not useful
        </button>
      </div>
      <p className={styles.note}>Alfred found this by counting, for free. “Suggest a change” asks Claude in the chat, and nothing changes until you confirm it.</p>
    </>
  )
}
