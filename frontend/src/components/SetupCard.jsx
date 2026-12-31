import { useEffect, useState } from 'react'
import { Plug, CircleCheck, CircleX } from 'lucide-react'
import request, { sendJson } from '../hooks/request'
import styles from './SetupCard.module.css'

const HEADINGS = {
  add: 'Connect', discovered: 'Connect', sign_in: 'Sign in again to', reconfigure: 'Change', repair: 'Repair',
}

function startingValues(fields) {
  return Object.fromEntries(fields.map(f => [f.name, f.value ?? { boolean: false, multi: [] }[f.type] ?? '']))
}

/** What Home Assistant expects: numbers as numbers, and nothing for what was left empty. */
function toSend(fields, values) {
  return Object.fromEntries(fields
    .filter(f => values[f.name] !== '')
    .map(f => [f.name, f.type === 'number' ? Number(values[f.name]) : values[f.name]]))
}

function Field({ field, value, onChange }) {
  const { name, label, help, type, required, options, error } = field
  // An option's value isn't always text, and a <select> only knows text
  const pick = (text) => options.find(o => String(o.value) === text)?.value ?? ''
  if (type === 'boolean') {
    return (
      <label className={styles.check}>
        <input type="checkbox" checked={!!value} onChange={e => onChange(e.target.checked)} />
        <span>{label}{help && <small>{help}</small>}</span>
      </label>
    )
  }
  if (type === 'multi') {
    return (
      <fieldset className={styles.field}>
        <legend>{label}</legend>
        {options.map(o => (
          <label key={o.value} className={styles.check}>
            <input
              type="checkbox" checked={value.includes(o.value)}
              onChange={e => onChange(e.target.checked ? [...value, o.value] : value.filter(v => v !== o.value))}
            />
            <span>{o.label}</span>
          </label>
        ))}
      </fieldset>
    )
  }
  return (
    <label className={styles.field}>
      <span>{label}</span>
      {type === 'select' ? (
        <select value={String(value)} required={required} onChange={e => onChange(pick(e.target.value))}>
          <option value="" disabled={required}>Choose…</option>
          {options.map(o => <option key={o.value} value={String(o.value)}>{o.label}</option>)}
        </select>
      ) : (
        <input
          name={name} type={type} required={required} value={value} onChange={e => onChange(e.target.value)}
          autoComplete={type === 'password' ? 'new-password' : 'off'} autoCapitalize="none" spellCheck={false}
          {...(type === 'number' && { min: field.min, max: field.max, step: field.whole ? 1 : 'any' })}
        />
      )}
      {help && <small>{help}</small>}
      {error && <small className={styles.error}>{error}</small>}
    </label>
  )
}

/**
 * One of Home Assistant's own forms. The answers go to Home Assistant through the backend and
 * are not part of the chat, so Claude never sees them.
 */
export default function SetupCard({ kind, integration, id, name, onDone }) {
  const [step, setStep] = useState(null)
  const [values, setValues] = useState({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const url = step && `api/setup/${step.flow}/${step.flow_id}`

  const run = async (ask) => {
    setBusy(true)
    setError(null)
    try {
      const next = await ask()
      // Only the first answer says whose form it is
      setStep(prev => ({ ...next, ours: prev ? prev.ours : next.ours }))
      setValues(startingValues(next.fields ?? []))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }
  const send = (answers) => run(() => sendJson('POST', url, { integration, values: answers }))

  useEffect(() => {
    if (step?.status !== 'wait') return
    let timer
    const look = async () => {
      try {
        const next = await request(`${url}?integration=${integration}`)
        setStep(prev => ({ ...next, ours: prev.ours }))
        setValues(startingValues(next.fields ?? []))
      } catch (err) {
        setError(err.message)
      }
    }
    timer = setTimeout(look, 3000)
    return () => clearTimeout(timer)
  }, [step, url, integration])

  const isDone = step?.status === 'done'
  const entryId = step?.entry_id // of what was connected just now
  useEffect(() => {
    if (isDone) onDone?.(entryId)
  }, [isDone, entryId, onDone])

  const cancel = () => {
    if (step.ours) fetch(url, { method: 'DELETE' }).catch(() => {})
    setStep(null)
    setValues({})
    setError(null)
  }

  const status = step?.status
  const Icon = { done: CircleCheck, stopped: CircleX }[status] ?? Plug
  return (
    <section className={styles.card} aria-label={`${HEADINGS[kind]} ${name}`}>
      <p className={styles.heading}>
        <Icon size={18} className={status === 'done' ? styles.done : styles.icon} />
        <span>{HEADINGS[kind]} {name}</span>
      </p>
      {step?.title && <p className={styles.title}>{step.title}</p>}
      {step?.description && <p className={styles.text}>{step.description}</p>}
      {!step && (
        <>
          <p className={styles.text}>What you fill in goes straight to Home Assistant. It isn&apos;t part of this chat.</p>
          <button className={styles.primary} disabled={busy}
            onClick={() => run(() => sendJson('POST', 'api/setup', { kind, integration, id }))}>
            {busy ? 'Opening…' : 'Start'}
          </button>
        </>
      )}
      {status === 'form' && (
        <form onSubmit={e => { e.preventDefault(); send(toSend(step.fields, values)) }}>
          {step.fields.map(f => (
            <Field key={f.name} field={f} value={values[f.name] ?? ''}
              onChange={v => setValues(prev => ({ ...prev, [f.name]: v }))} />
          ))}
          {step.error && <p className={styles.error} role="alert">{step.error}</p>}
          <div className={styles.buttons}>
            <button type="button" className={styles.secondary} onClick={cancel}>Cancel</button>
            <button className={styles.primary} disabled={busy}>{busy ? 'Connecting…' : 'Continue'}</button>
          </div>
        </form>
      )}
      {status === 'menu' && step.options.map(o => (
        <button key={o.value} className={styles.option} disabled={busy} onClick={() => send({ next_step_id: o.value })}>
          {o.label}
        </button>
      ))}
      {status === 'wait' && <button className={styles.secondary} onClick={cancel}>Cancel</button>}
      {status === 'elsewhere' && (
        <a className={styles.primary} href={step.link} target="_blank" rel="noreferrer">Open Home Assistant</a>
      )}
      {error && <p className={styles.error} role="alert">{error}</p>}
    </section>
  )
}
