import { useCallback, useEffect, useState } from 'react'
import request, { sendJson } from '../hooks/request'
import styles from './ProfilePanel.module.css'

const MAX_SHOWN = 30

/** Lets admins mark devices that members may not use or see. */
export default function AdminOnly() {
  const [devices, setDevices] = useState(null)
  const [query, setQuery] = useState('')
  const [error, setError] = useState(null)

  const load = useCallback(
    () => request('api/admin-only').then(body => setDevices(body.devices)).catch(err => setError(err.message)), []
  )
  useEffect(() => { load() }, [load])

  const mark = async (device, adminOnly) => {
    setError(null)
    try {
      await sendJson('PUT', `api/admin-only/${encodeURIComponent(device.entity_id)}`, { admin_only: adminOnly })
    } catch (err) {
      setError(err.message)
    }
    await load()
  }

  const words = query.toLowerCase().split(/\s+/).filter(Boolean)
  const found = (devices || []).filter(d => words.length
    ? words.every(w => `${d.name} ${d.area} ${d.entity_id}`.toLowerCase().includes(w))
    : d.marked)

  return (
    <section className={styles.section}>
      <h3 className={styles.heading}>Admin-only devices</h3>
      <p className={styles.note}>
        Members never get locks, garage doors, gates, alarms, sirens, cameras, thermostats, heaters, water
        valves, people’s locations, or plugs named after things that must stay on, such as a fridge or router.
        Mark anything else here, such as a plug whose name doesn’t say what it does. Members then can’t use it or
        see it, and scenes, groups and scripts that change it are off limits to them too.
      </p>
      {error && <p className={styles.error} role="alert">{error}</p>}
      <label className={styles.field}>
        Find a device
        <input type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Name, room or entity id" />
      </label>
      {devices && !found.length && <p className={styles.note}>{words.length ? 'Nothing found.' : 'Nothing marked yet.'}</p>}
      {found.slice(0, MAX_SHOWN).map(d => (
        <label key={d.entity_id} className={styles.device}>
          <input type="checkbox" checked={d.always || d.marked} disabled={d.always && !d.marked}
            onChange={e => mark(d, e.target.checked)} />
          <span className={styles.deviceName}>
            {d.name}
            <span className={styles.hint}>{[d.area, d.entity_id, d.always && 'always admin-only'].filter(Boolean).join(' · ')}</span>
          </span>
        </label>
      ))}
      {found.length > MAX_SHOWN && <p className={styles.note}>{found.length - MAX_SHOWN} more. Type more of the name.</p>}
    </section>
  )
}
