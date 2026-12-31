import { useEffect, useState } from 'react'
import { Check, Copy, X } from 'lucide-react'
import { cannotCopy, copyText } from '../hooks/copyText'
import styles from './CopyButton.module.css'

const UPDATE_APP = 'Update the Home Assistant app on this Mac to copy'

/** Copies `text`, and shows whether that worked. */
export default function CopyButton({ text, label = 'Copy' }) {
  const [result, setResult] = useState(null) // 'Copied' or why not, for a moment
  useEffect(() => {
    if (!result) return
    const timer = setTimeout(() => setResult(null), result === UPDATE_APP ? 8000 : 2000)
    return () => clearTimeout(timer)
  }, [result])

  const Icon = !result ? Copy : result === 'Copied' ? Check : X
  return (
    <button
      type="button"
      className={styles.button}
      onClick={async () => setResult(await copyText(text) ? 'Copied' : cannotCopy() ? UPDATE_APP : "Couldn't copy")}
      aria-label={result ?? label}
      title={result ?? label}
    >
      <Icon size={14} />
      {result === UPDATE_APP && <span className={styles.note} role="alert">{result}</span>}
    </button>
  )
}
