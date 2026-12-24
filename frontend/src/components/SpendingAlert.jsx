import { useEffect, useState } from 'react'
import request, { sendJson } from '../hooks/request'
import styles from './SpendingPanel.module.css'

const AMOUNTS = [1, 2, 5, 10, 20, 50]

const phoneName = (service) => service.replace('mobile_app_', '').replaceAll('_', ' ')

const place = (phone) => (phone ? phoneName(phone) : 'Home Assistant’s notifications')

/** After how many dollars Alfred sends an alert, and where to. */
export default function SpendingAlert({ spent }) {
  const [alert, setAlert] = useState(null)
  const [isBusy, setIsBusy] = useState(false)
  const [sentTo, setSentTo] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let current = true
    request('api/usage/alert')
      .then(data => { if (current) setAlert(data) })
      .catch(err => { if (current) setError(err.message) })
    return () => { current = false }
  }, [])

  const run = async (action) => {
    setError(null)
    setSentTo(null)
    setIsBusy(true)
    try {
      await action()
    } catch (err) {
      setError(err.message)
    } finally {
      setIsBusy(false)
    }
  }

  const change = (part) => run(async () => setAlert(await sendJson('PUT', 'api/usage/alert', part)))
  const test = () => run(async () => setSentTo(place((await sendJson('POST', 'api/usage/alert/test', {})).phone)))

  if (!alert) return error && <p className={styles.error}>{error}</p>

  const { every, phone, phones } = alert
  const amounts = every && !AMOUNTS.includes(every) ? [...AMOUNTS, every].sort((a, b) => a - b) : AMOUNTS

  return (
    <>
      <label className={styles.setting}>
        <span>Alert me each time this much is spent</span>
        <select value={every} disabled={isBusy} onChange={e => change({ every: Number(e.target.value) })}>
          <option value={0}>Off</option>
          {amounts.map(a => <option key={a} value={a}>${a}</option>)}
        </select>
      </label>

      {every > 0 && phones && (
        <>
          <label className={styles.setting}>
            <span>Send it to</span>
            <select value={phone} disabled={isBusy} onChange={e => change({ phone: e.target.value })}>
              <option value="">{place('')}</option>
              {phones.map(p => <option key={p} value={p}>{phoneName(p)}</option>)}
            </select>
          </label>
          <button className={styles.testBtn} disabled={isBusy} onClick={test}>Send a test</button>
        </>
      )}

      {error && <p className={styles.error}>{error}</p>}
      {sentTo && <p className={styles.note} role="status">Test sent to {sentTo}.</p>}
      {every > 0 && (
        <p className={styles.note}>
          Next alert at ${(Math.floor(spent / every) + 1) * every}, all models together. It costs nothing to send.
          {phones && !phone && ' Everyone who signs in to Home Assistant can see its notifications.'}
          {!phones && ' Home Assistant isn’t answering, so you can’t choose where it goes right now.'}
        </p>
      )}
    </>
  )
}
