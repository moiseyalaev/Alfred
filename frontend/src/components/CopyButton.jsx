import { useEffect, useState } from 'react'
import { Check, Copy, X } from 'lucide-react'
import { copyText } from '../hooks/copyText'
import styles from './CopyButton.module.css'

/** Copies `text`, and shows whether that worked. */
export default function CopyButton({ text, label = 'Copy' }) {
  const [result, setResult] = useState(null) // 'Copied' or "Couldn't copy", for a moment
  useEffect(() => {
    if (!result) return
    const timer = setTimeout(() => setResult(null), 2000)
    return () => clearTimeout(timer)
  }, [result])

  const Icon = !result ? Copy : result === 'Copied' ? Check : X
  return (
    <button
      type="button"
      className={styles.button}
      onClick={async () => setResult(await copyText(text) ? 'Copied' : "Couldn't copy")}
      aria-label={result ?? label}
      title={result ?? label}
    >
      <Icon size={14} />
    </button>
  )
}
