import { useState } from 'react'
import { ThumbsDown, ThumbsUp } from 'lucide-react'
import when from '../hooks/when'
import styles from './WorkshopView.module.css'

const at = seconds => when(new Date(seconds * 1000).toISOString())

/** One idea for an automation: why, and how it did on the days after it was noted. */
export default function IdeaDetail({ item, onJudge }) {
  const { name, why, lines, since, is_unsure: isUnsure, noted_at: notedAt, verdict } = item
  const buttons = [['good', 'Good idea', ThumbsUp], ['bad', 'Not useful', ThumbsDown]]
  return (
    <>
      <div className={styles.titleRow}><h2>{name}</h2></div>
      <p className={styles.description}>{why}</p>
      {isUnsure && <p className={styles.note}>Alfred has seen this too little to be sure that it is a habit.</p>}
      {lines.length > 0 && <ul className={styles.details}>{lines.map(line => <li key={line}>{line}</li>)}</ul>}
      {since && (
        <p>
          {since.ran
            ? `Judged on what happened after ${at(notedAt)}: it would have run ${since.ran} times, and ${since.right} of those times you did it yourself.`
            : `Noted ${at(notedAt)}. Nothing to judge it by yet.`}
        </p>
      )}
      <div className={styles.verdict}>
        {buttons.map(([id, label, Icon]) => (
          <button key={id} type="button" className={verdict === id ? styles.primary : styles.button} aria-pressed={verdict === id}
            onClick={() => onJudge(verdict === id ? null : id)}>
            <Icon size={16} aria-hidden="true" /> {label}
          </button>
        ))}
      </div>
      <p className={styles.note}>Alfred only notes ideas for now. He hasn’t built or changed anything.</p>
    </>
  )
}

/** What is kept to find ideas, and the way to stop it. */
export function IdeaSettings({ is_watching: isWatching, is_looking: isLooking, has_failed: hasFailed, looked_at: lookedAt, read_at: readAt, left_out: leftOut, changes, first_change: first, keep_days: days, onChange }) {
  const [isBusy, setIsBusy] = useState(false)
  const [isSure, setIsSure] = useState(false)
  const run = async (...args) => {
    setIsBusy(true)
    await onChange(...args)
    setIsBusy(false)
    setIsSure(false)
  }
  return (
    <div className={styles.ideaSettings}>
      <p className={styles.note}>
        {isLooking ? `Alfred is reading what happened at home${readAt ? `, up to ${at(readAt)} so far` : ''}. The first time takes a few minutes. ` : ''}
        {!isLooking && hasFailed && 'Home Assistant didn’t answer the last time. Alfred tries again by himself. '}
        {isWatching ? 'Alfred looks for habits once a day, without Claude.' : 'Alfred isn’t looking for habits.'}
        {lookedAt && ` Last looked ${at(lookedAt)}.`}
        {changes > 0 && ` He keeps ${changes.toLocaleString()} changes since ${at(first)}, for up to ${days} days, only here.`}
        {leftOut > 0 && ` ${leftOut} ${leftOut === 1 ? 'device changes' : 'devices change'} too often to be useful and ${leftOut === 1 ? 'is' : 'are'} left out.`}
      </p>
      {isSure && <p className={styles.note}>Backups you made earlier still hold a copy. If you start again, Alfred rereads the last 10 days from Home Assistant.</p>}
      <div className={styles.verdict}>
        {isWatching && <button type="button" className={styles.button} disabled={isBusy || isLooking} onClick={() => run('POST', '/look')}>{isBusy || isLooking ? 'Looking…' : 'Look now'}</button>}
        <button type="button" className={styles.button} disabled={isBusy} onClick={() => run('PUT', '/watching', { on: !isWatching })}>{isWatching ? 'Stop looking' : 'Start looking'}</button>
        {(changes > 0 || lookedAt) && (
          <button type="button" className={styles.button} disabled={isBusy} onClick={() => isSure ? run('DELETE') : setIsSure(true)}>
            {isSure ? 'Delete ideas and history?' : 'Forget everything'}
          </button>
        )}
      </div>
    </div>
  )
}
