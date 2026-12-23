import { useState } from 'react'
import { ChevronLeft, CircleCheck, CirclePlus, CirclePower, TriangleAlert } from 'lucide-react'
import ActionConfirm from './ActionConfirm'
import AutomationDetail from './AutomationDetail'
import ConnectionDetail from './ConnectionDetail'
import when from '../hooks/when'
import styles from './WorkshopView.module.css'

const TABS = [['automations', 'Automations'], ['connections', 'Connections']]
const ICONS = {
  problem: <TriangleAlert size={18} className={styles.problem} aria-label="Problem" />,
  new: <CirclePlus size={18} className={styles.new} aria-label="New" />,
  ok: <CircleCheck size={18} className={styles.ok} aria-label="Works" />,
  off: <CirclePower size={18} className={styles.off} aria-label="Turned off" />,
}

function rowOf({ id, name, problem, is_on: isOn, last_ran: lastRan, runs }) {
  if (problem) return { id, name, level: 'problem', status: 'Needs a look' }
  if (!isOn) return { id, name, level: 'off', status: 'Turned off' }
  if (runs[0]?.result === 'held') return { id, name, level: 'ok', status: `${runs[0].text}, ${when(runs[0].at)}` }
  return { id, name, level: 'ok', status: lastRan ? `Last ran ${when(lastRan)}` : 'Has not run yet' }
}

/** Automations and connections: what each one does, whether it works, and the way to a fix. */
export default function WorkshopView({ workshop, isPhone, tab, onTab, picked, onPick, onAsk, onEdit, input }) {
  const [onlyNeedy, setOnlyNeedy] = useState(false)
  const isConnections = tab === 'connections'
  const { list: items, error: listError } = workshop[tab]
  const rows = items?.map(i => isConnections ? i : rowOf(i)) ?? []
  const needy = rows.filter(r => r.level === 'problem' || r.level === 'new')
  const item = items?.find(i => i.id === picked) ?? (isPhone ? null : items?.[0])

  const list = (
    <div className={styles.list}>
      <div className={styles.tabs}>
        {TABS.map(([id, label]) => (
          <button key={id} type="button" aria-pressed={tab === id} className={styles.tab} onClick={() => onTab(id)}>{label}</button>
        ))}
      </div>
      {rows.length > 0 && (
        <div className={styles.summary}>
          <span>{needy.length === 0 ? 'Nothing needs a look' : `${needy.length} ${needy.length === 1 ? 'needs' : 'need'} a look`}</span>
          {(needy.length > 0 || onlyNeedy) && (
            <button type="button" className={styles.link} onClick={() => setOnlyNeedy(!onlyNeedy)}>
              {onlyNeedy ? 'Show all' : 'Show only those'}
            </button>
          )}
        </div>
      )}
      {!items && <p className={styles.note}>{listError ?? 'Reading them from Home Assistant…'}</p>}
      {items?.length === 0 && (
        <p className={styles.note}>There are none yet.{!isConnections && ' Describe one to Alfred and he builds it.'}</p>
      )}
      <ul>
        {(onlyNeedy ? needy : rows).map(row => (
          <li key={row.id}>
            <button type="button" className={styles.row} aria-current={row.id === item?.id || undefined} onClick={() => onPick(row.id)}>
              {ICONS[row.level]}
              <span className={styles.rowText}>{row.name}<small>{row.status}</small></span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  )

  const detail = item && (
    <div className={styles.detail}>
      {isPhone && (
        <button type="button" className={styles.back} onClick={() => onPick(null)}>
          <ChevronLeft size={18} aria-hidden="true" /> All {tab}
        </button>
      )}
      {(workshop.error || listError) && <p className={styles.alert} role="alert">{workshop.error || listError}</p>}
      {workshop.asking && <ActionConfirm key={workshop.asking.id} actions={[workshop.asking.text]} onAnswer={workshop.answer} />}
      {isConnections
        ? <ConnectionDetail key={item.id} item={item} onRepair={workshop.repair} onAsk={onAsk} onDone={workshop.refresh} />
        : <AutomationDetail key={item.id} item={item} onTurn={workshop.turn} onAsk={onAsk} onEdit={onEdit} />}
    </div>
  )

  return (
    <div className={styles.view}>
      {!(isPhone && item) && list}
      {isPhone ? detail : <div className={styles.main}>{detail || <div className={styles.detail} />}{input}</div>}
      {isPhone && input}
    </div>
  )
}
