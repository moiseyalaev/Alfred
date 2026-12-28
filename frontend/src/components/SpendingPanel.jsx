import { useEffect, useState } from 'react'
import { X } from 'lucide-react'
import SpendingAlert from './SpendingAlert'
import request, { sendJson } from '../hooks/request'
import styles from './SpendingPanel.module.css'

const ROLES = { chat: 'Everyday chat', member: 'Everyday chat, members', expert: 'Building and debugging', hard: 'Hard cases' }
const LIMITS = [25, 50, 100, 200, 500] // cents
const DAYS = Array.from({ length: 31 }, (_, i) => i + 1)

const formatDate = (iso) => new Date(iso).toLocaleString(undefined, {
  month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
})

const formatDollars = (usd) => (usd > 0 && usd < 0.01 ? 'under $0.01' : `$${usd.toFixed(2)}`)

function timeLeft(iso) {
  const hours = (new Date(iso) - Date.now()) / 3_600_000
  if (hours < 24) return 'in less than a day'
  const days = Math.round(hours / 24)
  return `in ${days} day${days !== 1 ? 's' : ''}`
}

/** What the app spent on the Claude API in this billing cycle, and when that resets. */
export default function SpendingPanel({ onClose }) {
  const [usage, setUsage] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let current = true
    request('api/usage')
      .then(data => { if (current) setUsage(data) })
      .catch(err => { if (current) setError(err.message) })
    return () => { current = false }
  }, [])

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  const change = async (what, path, body) => {
    setError(null)
    try {
      setUsage(await sendJson('PUT', path, body))
    } catch (err) {
      setError(`Could not change the ${what}: ${err.message}`)
    }
  }
  const changeDay = (day) => change('day', 'api/usage/reset-day', { day })
  const changeLimit = (cents) => change('limit', 'api/usage/message-limit', { cents })

  const unpriced = usage?.models.reduce((sum, m) => sum + m.requests_without_price, 0)
  const limit = usage?.message_limit
  const limits = limit && !LIMITS.includes(limit) ? [...LIMITS, limit].sort((a, b) => a - b) : LIMITS
  const startedMidCycle = usage?.counting_since > usage?.since

  return (
    <div className={styles.panel} role="dialog" aria-label="API spending">
      <div className={styles.header}>
        <h2 className={styles.title}>API spending</h2>
        <button className={styles.iconBtn} onClick={onClose} title="Close spending">
          <X size={16} />
        </button>
      </div>

      <div className={styles.body}>
        {error && <p className={styles.error}>{error}</p>}
        {!usage && !error && <p className={styles.note}>Loading…</p>}

        {usage && (
          <>
            <div className={styles.summary}>
              <p className={styles.total}>{formatDollars(usage.cost_usd)}</p>
              <p>spent by this app since {formatDate(startedMidCycle ? usage.counting_since : usage.since)}</p>
              <p className={styles.reset}>
                Resets {formatDate(usage.resets_at)}, {timeLeft(usage.resets_at)}
              </p>
            </div>

            {usage.models.map(m => (
              <div key={`${m.role}-${m.model}`} className={styles.row}>
                <span className={styles.rowMain}>
                  <span className={styles.rowName}>{ROLES[m.role]}</span>
                  <span className={styles.rowMeta}>
                    {m.model}, {m.requests.toLocaleString()} request{m.requests !== 1 ? 's' : ''}
                  </span>
                </span>
                <span className={styles.amount}>
                  {m.requests_without_price === m.requests ? 'price unknown' : formatDollars(m.cost_usd)}
                </span>
              </div>
            ))}
            {usage.models.length === 0 && <p className={styles.note}>Nothing used in this cycle yet.</p>}
            {unpriced > 0 && (
              <p className={styles.warning}>
                The total leaves out {unpriced} request{unpriced !== 1 ? 's' : ''} to a model whose price the app doesn’t know.
                The limit for one message can’t hold there either.
              </p>
            )}

            <label className={styles.setting}>
              <span>Most that one message may cost</span>
              <select value={usage.message_limit} onChange={e => changeLimit(Number(e.target.value))}>
                <option value={0}>No limit</option>
                {limits.map(c => <option key={c} value={c}>{formatDollars(c / 100)}</option>)}
              </select>
            </label>
            {usage.message_limit > 0 && (
              <p className={styles.note}>
                Alfred stops before a reply costs more, says what he had already done, and goes on if you ask him to.
                The limit is for everyone, and goes by the same estimate as this screen, so it can be a few cents off.
              </p>
            )}

            <SpendingAlert spent={usage.cost_usd} />

            <label className={styles.setting}>
              <span>Resets each month on day</span>
              <select value={usage.reset_day} onChange={e => changeDay(Number(e.target.value))}>
                {DAYS.map(d => <option key={d} value={d}>{d}</option>)}
              </select>
            </label>
            <p className={styles.note}>
              Your API key can’t read your billing dates. Day 1 is when Anthropic’s monthly spend limits
              reset (midnight UTC). If you use the monthly credits of a Claude plan, pick the day your plan renews.
            </p>
            <p className={styles.note}>
              This is an estimate from the tokens this app used and Anthropic’s list prices. Anything else
              that uses the same key or account isn’t included. Your real bill and remaining credits are in
              the <a href="https://platform.claude.com/spending/billing" target="_blank" rel="noreferrer">Claude Console</a>.
            </p>
          </>
        )}
      </div>
    </div>
  )
}
