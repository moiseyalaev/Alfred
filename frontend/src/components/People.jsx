import { useCallback, useEffect, useState } from 'react'
import request, { sendJson } from '../hooks/request'
import ConfirmModal from './ConfirmModal'
import styles from './ProfilePanel.module.css'

const ROLES = { admin: 'Admin', member: 'Member' }

/** Everyone who can sign in, for admins to manage. */
export default function People({ me, Form }) {
  const [people, setPeople] = useState(null)
  const [error, setError] = useState(null)
  const [removing, setRemoving] = useState(null)

  const load = useCallback(() => request('api/users').then(setPeople).catch(err => setError(err.message)), [])
  useEffect(() => { load() }, [load])

  const change = async (method, user, body = {}) => {
    setError(null)
    try {
      await sendJson(method, `api/users/${user.id}`, body)
    } catch (err) {
      setError(err.message)
    }
    await load()
  }

  const resetPassword = (user) => async (form) => sendJson('PATCH', `api/users/${user.id}`, form)

  const add = async (form) => {
    await sendJson('POST', 'api/users', form)
    await load()
  }

  const haUsers = people?.home_assistant_users
  const nameInHa = (id) => haUsers?.find(p => p.id === id)?.name

  return (
    <>
      <section className={styles.section}>
        <h3 className={styles.heading}>People</h3>
        <p className={styles.note}>
          Members control ordinary devices and ask questions. Only admins use the devices listed under
          “Admin-only devices”, work on automations, see spending and manage people.
        </p>
        {error && <p className={styles.error} role="alert">{error}</p>}
        {people?.users.map(user => (
          <details key={user.id} className={styles.person}>
            <summary>
              <span className={styles.personName}>{user.name}{user.id === me.id && ' (you)'}</span>
              <span className={styles.badge}>{ROLES[user.role]}</span>
            </summary>
            <div className={styles.personBody}>
              {user.suggested_ha_user_id && (
                <div className={styles.suggestion}>
                  <span>Is this {nameInHa(user.suggested_ha_user_id)} in Home Assistant?</span>
                  <button className={styles.smallBtn}
                    onClick={() => change('PATCH', user, { ha_user_id: user.suggested_ha_user_id })}>
                    Yes, link them
                  </button>
                </div>
              )}
              <label className={styles.field}>
                Home Assistant user
                <select value={user.ha_user_id || ''} disabled={!haUsers}
                  onChange={e => change('PATCH', user, { ha_user_id: e.target.value || null })}>
                  <option value="">{haUsers ? 'Not linked' : 'Can’t reach Home Assistant'}</option>
                  {user.ha_user_id && !nameInHa(user.ha_user_id) && <option value={user.ha_user_id}>Linked</option>}
                  {haUsers?.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
                <span className={styles.hint}>Lets Alfred know who “I” is, as in “when I get home”.</span>
              </label>
              {user.id !== me.id && (
                <>
                  <label className={styles.field}>
                    Role
                    <select value={user.role} onChange={e => change('PATCH', user, { role: e.target.value })}>
                      {Object.entries(ROLES).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                    </select>
                    <span className={styles.hint}>Changing it signs {user.name} out.</span>
                  </label>
                  <Form title="Forgotten password" submitLabel="Set new password" onSubmit={resetPassword(user)}
                    doneText={`Set. ${user.name} is signed out everywhere.`}>
                    <label className={styles.field}>
                      New password
                      <input name="password" type="password" required minLength={12} autoComplete="new-password" />
                    </label>
                  </Form>
                  <button className={styles.remove} onClick={() => setRemoving(user)}>Remove {user.name}</button>
                </>
              )}
            </div>
          </details>
        ))}
      </section>

      <Form title="Add someone" submitLabel="Add" doneText="Added. Tell them their username and password." onSubmit={add}>
        <label className={styles.field}>
          Name
          <input name="name" required maxLength={64} autoComplete="off" />
        </label>
        <label className={styles.field}>
          Username
          <input name="username" required maxLength={64} autoComplete="off" autoCapitalize="none" spellCheck={false} />
        </label>
        <label className={styles.field}>
          First password
          <input name="password" type="password" required minLength={12} autoComplete="new-password" />
          <span className={styles.hint}>At least 12 characters. They can change it in their profile.</span>
        </label>
        <label className={styles.field}>
          Role
          <select name="role" defaultValue="member">
            <option value="member">Member</option>
            <option value="admin">Admin</option>
          </select>
        </label>
      </Form>

      <ConfirmModal
        open={!!removing}
        title={removing ? `Remove ${removing.name}?` : ''}
        body="They are signed out, and their profile and chats are deleted. This cannot be undone."
        confirmLabel="Remove"
        cancelLabel="Cancel"
        onConfirm={() => { change('DELETE', removing); setRemoving(null) }}
        onCancel={() => setRemoving(null)}
      />
    </>
  )
}
