import { useState } from 'react'
import { Zap } from 'lucide-react'
import styles from './SignIn.module.css'

function Card({ title, children }) {
  return (
    <main className={styles.page}>
      <div className={styles.card}>
        <div className={styles.logo}><Zap size={24} /></div>
        <h1 className={styles.title}>{title}</h1>
        {children}
      </div>
    </main>
  )
}

/** Sign in, or create the first account when there is none. */
export default function SignIn({ needsSetup, onSignIn, onSetUp }) {
  const [error, setError] = useState(null)
  const [isBusy, setIsBusy] = useState(false)

  const submit = async (e) => {
    e.preventDefault()
    const form = Object.fromEntries(new FormData(e.target))
    setError(null)
    setIsBusy(true)
    try {
      await (needsSetup ? onSetUp(form) : onSignIn(form))
    } catch (err) {
      setError(err.message)
      setIsBusy(false)
    }
  }

  return (
    <Card title={needsSetup ? 'Create the first account' : 'Sign in'}>
      <form className={styles.form} onSubmit={submit}>
        {needsSetup && (
          <>
            <p className={styles.note}>
              This account is an admin and can add other people later. To show that the app is yours,
              enter the setup code it just printed where it runs: in its terminal window, or
              with <code>docker compose logs</code>.
            </p>
            <label className={styles.field}>
              Setup code
              <input name="code" required autoFocus autoComplete="off" autoCapitalize="characters" spellCheck={false} />
            </label>
            <label className={styles.field}>
              Your name
              <input name="name" required maxLength={64} autoComplete="name" />
            </label>
          </>
        )}
        <label className={styles.field}>
          Username
          <input name="username" required maxLength={64} autoFocus={!needsSetup} autoComplete="username" autoCapitalize="none" spellCheck={false} />
        </label>
        <label className={styles.field}>
          Password
          <input
            name="password" type="password" required minLength={needsSetup ? 12 : undefined}
            autoComplete={needsSetup ? 'new-password' : 'current-password'}
          />
          {needsSetup && <span className={styles.hint}>At least 12 characters. A few words in a row work well.</span>}
        </label>
        {error && <p className={styles.error} role="alert">{error}</p>}
        <button className={styles.submit} disabled={isBusy}>
          {needsSetup ? 'Create account' : 'Sign in'}
        </button>
      </form>
    </Card>
  )
}

function Problem({ message, onRetry }) {
  return (
    <Card title="Can’t open the assistant">
      <p className={styles.note}>{message}</p>
      <button className={styles.submit} onClick={onRetry}>Try again</button>
    </Card>
  )
}

SignIn.Problem = Problem
