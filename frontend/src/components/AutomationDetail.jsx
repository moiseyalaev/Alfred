import { Pencil, Wrench } from 'lucide-react'
import AlfredFace from './AlfredFace'
import idForChat from '../hooks/idForChat'
import when from '../hooks/when'
import styles from './WorkshopView.module.css'

const PARTS = [
  { part: 'when', label: 'When', none: 'Nothing starts it by itself' },
  { part: 'only_if', label: 'Only if', none: 'Nothing else to check' },
  { part: 'then', label: 'Then', none: 'Nothing happens' },
]

function Step({ label, lines, none, isProblem }) {
  return (
    <section className={`${styles.step} ${isProblem ? styles.broken : ''}`}>
      <h3>{label}{isProblem && <span>Problem here</span>}</h3>
      {lines.length === 0 && <p className={styles.none}>{none}</p>}
      {lines.length === 1 && <p>{lines[0]}</p>}
      {lines.length > 1 && <ul>{lines.map((line, i) => <li key={i}>{line}</li>)}</ul>}
    </section>
  )
}

function noRuns({ is_on: isOn, last_ran: lastRan }) {
  if (!isOn) return 'It is turned off, so nothing starts it.'
  if (lastRan) return `It last ran ${when(lastRan)}. Home Assistant no longer has the details.`
  return 'It has not run yet.'
}

/** An automation as When, Only if and Then. */
export function Steps({ steps, problem }) {
  return (
    <div className={styles.steps}>
      {PARTS.map(({ part, label, none }) => (
        <Step key={part} label={label} none={none} lines={steps[part]} isProblem={problem?.part === part} />
      ))}
    </div>
  )
}

/** One automation in plain words, with what is wrong and its last runs. */
export default function AutomationDetail({ item, onTurn, onAsk, onEdit }) {
  const { name, description, steps, problem, runs, is_on: isOn } = item
  return (
    <>
      <div className={styles.titleRow}>
        <h2>{name}</h2>
        {item.entity_id && (
          <button type="button" className={styles.button} onClick={() => onTurn(item, !isOn)}>{isOn ? 'Turn off' : 'Turn on'}</button>
        )}
        <button type="button" className={styles.button} onClick={() => onEdit(item)}><Pencil size={15} aria-hidden="true" /> Edit</button>
      </div>
      {description && <p className={styles.description}>{description}</p>}
      <Steps steps={steps} problem={problem} />
      {problem && (
        <div className={styles.verdict}>
          <span className={styles.face}><AlfredFace /></span>
          <p>{problem.text}</p>
          <button
            type="button"
            className={styles.primary}
            onClick={() => onAsk(`Find out why ${idForChat(item)} doesn't work, and suggest fixes.`)}
          >
            <Wrench size={16} aria-hidden="true" /> Find a fix
          </button>
        </div>
      )}
      <section>
        <h3 className={styles.heading}>Last runs</h3>
        {runs.length === 0 && <p className={styles.note}>{noRuns(item)}</p>}
        <ul className={styles.runs}>
          {runs.map(run => (
            <li key={run.at}>
              <span className={`${styles.dot} ${styles[run.result]}`} aria-hidden="true" />
              <time dateTime={run.at}>{when(run.at)}</time>
              <span>{run.text}{run.error && <small>{run.error}</small>}</span>
            </li>
          ))}
        </ul>
      </section>
    </>
  )
}
