import { useEffect, useState } from 'react'
import { LogOut, X } from 'lucide-react'
import { sendJson } from '../hooks/request'
import AdminOnly from './AdminOnly'
import People from './People'
import styles from './ProfilePanel.module.css'

/** Runs a form's request, and says below the form how it went. */
function Form({ title, submitLabel, doneText, onSubmit, children }) {
  const [result, setResult] = useState(null) // { ok, text }

  const submit = async (e) => {
    e.preventDefault()
    const form = e.target
    setResult(null)
    try {
      await onSubmit(Object.fromEntries(new FormData(form)))
      setResult({ ok: true, text: doneText })
      if (form.querySelector('[type=password]')) form.reset()
    } catch (err) {
      setResult({ ok: false, text: err.message })
    }
  }

  return (
    <form className={styles.section} onSubmit={submit}>
      <h3 className={styles.heading}>{title}</h3>
      {children}
      {result && <p className={result.ok ? styles.done : styles.error} role="status">{result.text}</p>}
      <button className={styles.submit}>{submitLabel}</button>
    </form>
  )
}

/** Your own profile, and for admins everyone who can sign in. `onSignOut` is null in Home Assistant. */
export default function ProfilePanel({ user, version, onUserChange, onSignOut, onClose }) {
  const [error, setError] = useState(null)

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  const saveProfile = async (form) => onUserChange((await sendJson('PUT', 'api/auth/profile', form)).user)
  const savePassword = (form) => sendJson('POST', 'api/auth/password', form)

  return (
    <div className={styles.panel} role="dialog" aria-label="Your profile">
      <div className={styles.header}>
        <h2 className={styles.title}>{user.name}</h2>
        {onSignOut && (
          <button className={styles.signOut} onClick={() => onSignOut().catch(err => setError(err.message))}>
            <LogOut size={14} /> Sign out
          </button>
        )}
        <button className={styles.iconBtn} onClick={onClose} title="Close profile">
          <X size={16} />
        </button>
      </div>

      <div className={styles.body}>
        {error && <p className={styles.error}>{error}</p>}

        <Form title="Your profile" submitLabel="Save" doneText="Saved." onSubmit={saveProfile}>
          <label className={styles.field}>
            Name
            <input name="name" defaultValue={user.name} required maxLength={64} />
          </label>
          <label className={styles.field}>
            What Alfred should know about you
            <textarea
              name="about" defaultValue={user.about} rows={4} maxLength={1000}
              placeholder="My room is the office. I like the lights warm and dim in the evening."
            />
            <span className={styles.hint}>Sent to Claude with each of your messages, so leave out anything private.</span>
          </label>
        </Form>

        {onSignOut && (
          <Form title="Password" submitLabel="Change password" onSubmit={savePassword}
            doneText="Changed. Your other devices are signed out.">
            <input type="text" name="username" defaultValue={user.username} autoComplete="username" hidden readOnly />
            <label className={styles.field}>
              Current password
              <input name="current" type="password" required autoComplete="current-password" />
            </label>
            <label className={styles.field}>
              New password
              <input name="new" type="password" required minLength={12} autoComplete="new-password" />
              <span className={styles.hint}>At least 12 characters. A few words in a row work well.</span>
            </label>
          </Form>
        )}

        {onSignOut && user.role === 'admin' && <><People me={user} Form={Form} /><AdminOnly /></>}
        {!onSignOut && <p className={styles.note}>You are signed in through Home Assistant, which also decides who can open this app.</p>}
        {version && <p className={styles.note}>Alfred {version}</p>}
      </div>
    </div>
  )
}
