import { useState } from 'react'
import { ChevronLeft, CircleCheck, CirclePlus, CirclePower, Lightbulb, TriangleAlert } from 'lucide-react'
import ActionConfirm from './ActionConfirm'
import AutomationDetail from './AutomationDetail'
import ConnectionDetail from './ConnectionDetail'
import IdeaDetail, { IdeaSettings } from './IdeaDetail'
import when from '../hooks/when'
import styles from './WorkshopView.module.css'

const TABS = [['automations', 'Automations'], ['connections', 'Connections'], ['ideas', 'Ideas']]
const ICONS = {
  problem: <TriangleAlert size={18} className={styles.problem} aria-label="Problem" />,
  new: <CirclePlus size={18} className={styles.new} aria-label="New" />,
  ok: <CircleCheck size={18} className={styles.ok} aria-label="Works" />,
  idea: <Lightbulb size={18} className={styles.new} aria-label="Idea" />,
  off: <CirclePower size={18} className={styles.off} aria-label="Turned off" />,
}

function rowOf({ id, name, problem, is_on: isOn, last_ran: lastRan, runs }) {
  if (problem) return { id, name, level: 'problem', status: 'Needs a look' }
  if (!isOn) return { id, name, level: 'off', status: 'Turned off' }
  if (runs[0]?.result === 'held') return { id, name, level: 'ok', status: `${runs[0].text}, ${when(runs[0].at)}` }
  return { id, name, level: 'ok', status: lastRan ? `Last ran ${when(lastRan)}` : 'Has not run yet' }
}

// Closed ones are for who wants to see everything
const SECTIONS = [
  ['best', 'Best ideas'], ['noticed', 'Also noticed'],
  ['more', 'More ideas', true], ['automated', 'Probably automated already', true], ['judged', 'Judged by you', true],
]

function ideaRow({ id, name, verdict, since }) {
  if (verdict) return { id, name, level: verdict === 'good' ? 'ok' : 'off', status: verdict === 'good' ? 'Good idea' : 'Not useful' }
  return { id, name, level: 'idea', status: since?.ran ? `Right ${since.right} of ${since.ran} times since` : 'Noted' }
}

/** Automations, connections and ideas: what each one does, whether it works, and the way to a fix. */
export default function WorkshopView({ workshop, isPhone, tab, onTab, picked, onPick, onAsk, onEdit, input }) {
  const [onlyNeedy, setOnlyNeedy] = useState(false)
  const [opened, setOpened] = useState({})  // outlives the visit to an idea on a phone
  const isIdeas = tab === 'ideas'
  const { list: items, error: listError } = workshop[tab]
  const rows = items?.map({ automations: rowOf, connections: i => i, ideas: ideaRow }[tab]) ?? []
  const needy = rows.filter(r => r.level === 'problem' || r.level === 'new')
  const item = items?.find(i => i.id === picked) ?? (isPhone ? null : items?.[0])

  const listOf = shown => (
    <ul>
      {shown.map(row => (
        <li key={row.id}>
          <button type="button" className={styles.row} aria-current={row.id === item?.id || undefined} onClick={() => onPick(row.id)}>
            {ICONS[row.level]}
            <span className={styles.rowText}>{row.name}<small>{row.status}</small></span>
          </button>
        </li>
      ))}
    </ul>
  )

  const list = (
    <div className={styles.list}>
      <div className={styles.tabs}>
        {TABS.map(([id, label]) => (
          <button key={id} type="button" aria-pressed={tab === id} className={styles.tab} onClick={() => onTab(id)}>{label}</button>
        ))}
      </div>
      {rows.length > 0 && !isIdeas && (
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
        <p className={styles.note}>There are none yet.{tab === 'automations' && ' Describe one to Alfred and he builds it.'}</p>
      )}
      {!isIdeas && listOf(onlyNeedy ? needy : rows)}
      {isIdeas && SECTIONS.map(([id, title, isClosed]) => {
        const inside = items?.filter(i => i.section === id).map(ideaRow) ?? []
        if (inside.length === 0) return null
        return isClosed
          ? <details key={id} className={styles.section} open={opened[id] ?? false}
            onToggle={e => { const { open } = e.currentTarget; setOpened(was => ({ ...was, [id]: open })) }}><summary>{title} ({inside.length})</summary>{listOf(inside)}</details>
          : <section key={id} className={styles.section}><h3>{title}</h3>{listOf(inside)}</section>
      })}
      {isIdeas && workshop.ideas.data && <IdeaSettings {...workshop.ideas.data} onChange={workshop.changeIdeas} />}
      {isIdeas && items && listError && <p className={styles.alert} role="alert">{listError}</p>}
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
      {tab === 'automations' && <AutomationDetail key={item.id} item={item} onTurn={workshop.turn} onAsk={onAsk} onEdit={onEdit} />}
      {tab === 'connections' && <ConnectionDetail key={item.id} item={item} onRepair={workshop.repair} onAsk={onAsk} onDone={workshop.refresh} />}
      {isIdeas && <IdeaDetail key={item.id} item={item} onJudge={verdict => workshop.changeIdeas('PUT', `/${item.id}`, { verdict })} />}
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
