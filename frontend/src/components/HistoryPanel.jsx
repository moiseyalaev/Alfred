import { useState, useEffect } from 'react'
import { ArrowLeft, ChevronRight, RotateCcw, X } from 'lucide-react'
import useHistory from '../hooks/useHistory'
import ConfirmModal from './ConfirmModal'
import KindIcon from './KindIcon'
import styles from './HistoryPanel.module.css'

const SOURCES = {
  baseline: 'First saved copy',
  app: 'Changed in this app',
  restore: 'Restored in this app',
  home_assistant: 'Changed in Home Assistant',
}

const formatTime = (iso) => new Date(iso).toLocaleString(undefined, {
  month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
})

function lineClass(line) {
  if (line.startsWith('+')) return styles.lineAdded
  if (line.startsWith('-')) return styles.lineRemoved
  if (line.startsWith('@@')) return styles.lineGap
  return undefined
}

/** Full-screen browser for saved versions of automations, scripts and scenes. */
export default function HistoryPanel({ onClose }) {
  const history = useHistory()
  const { entry, versions, detail } = history
  const [query, setQuery] = useState('')
  const [confirming, setConfirming] = useState(null)

  useEffect(() => {
    if (confirming) return   // the modal handles its own Escape
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose, confirming])

  const q = query.trim().toLowerCase()
  const entries = history.entries?.filter(e => e.name.toLowerCase().includes(q))
  const isDeleted = history.status === 'deleted'

  const runRestore = () => {
    const id = confirming.id
    setConfirming(null)
    history.restore(id)
  }

  return (
    <div className={styles.panel} role="dialog" aria-label="Version history">
      <div className={styles.header}>
        {entry && (
          <button className={styles.iconBtn} onClick={() => history.open(null)} title="Back to all history">
            <ArrowLeft size={16} />
          </button>
        )}
        <h2 className={styles.title}>{entry ? entry.name : 'Version history'}</h2>
        <button className={styles.iconBtn} onClick={onClose} title="Close history">
          <X size={16} />
        </button>
      </div>

      <div className={styles.body}>
        {history.error && <p className={styles.error}>{history.error}</p>}

        {!entry && entries && (
          <>
            {history.entries.length > 0 && (
              <input
                className={styles.search}
                value={query}
                onChange={e => setQuery(e.target.value)}
                placeholder="Search automations, scripts and scenes"
                aria-label="Search automations, scripts and scenes"
              />
            )}
            {entries.length === 0 && (
              <p className={styles.note}>
                {q ? 'No matches.' : 'Nothing saved yet. Your automations are saved here a few seconds after the app connects to Home Assistant.'}
              </p>
            )}
            {entries.map(e => (
              <button key={`${e.kind}-${e.entry_id}`} className={styles.row} onClick={() => history.open(e)}>
                <KindIcon kind={e.kind} size={15} />
                <span className={styles.rowMain}>
                  <span className={styles.rowName}>{e.name}</span>
                  <span className={styles.rowMeta}>
                    {e.versions} version{e.versions !== 1 ? 's' : ''}, last saved {formatTime(e.last_saved)}
                  </span>
                </span>
                <ChevronRight size={15} />
              </button>
            ))}
          </>
        )}

        {entry && !versions && !history.error && <p className={styles.note}>Loading…</p>}
        {isDeleted && (
          <p className={styles.warning}>
            This {entry.kind} no longer exists in Home Assistant. Restoring a version brings it back.
          </p>
        )}
        {history.status === 'unknown' && (
          <p className={styles.warning}>Home Assistant can’t be reached, so newer changes may be missing.</p>
        )}

        {entry && versions?.map((v, i) => {
          const isCurrent = i === 0 && history.status === 'live'
          const isOpen = detail?.id === v.id
          return (
            <div key={v.id} className={styles.version}>
              <button className={styles.row} onClick={() => history.toggleVersion(v.id)} aria-expanded={isOpen}>
                <ChevronRight size={15} className={isOpen ? styles.chevronOpen : undefined} />
                <span className={styles.rowMain}>
                  <span className={styles.rowName}>{SOURCES[v.source]}</span>
                  <span className={styles.rowMeta}>{formatTime(v.created_at)}</span>
                </span>
                {isCurrent && <span className={styles.badge}>Current</span>}
                {v.added > 0 && <span className={styles.added}>+{v.added}</span>}
                {v.removed > 0 && <span className={styles.removed}>−{v.removed}</span>}
              </button>

              {isOpen && (
                <div className={styles.detail}>
                  {!isCurrent && detail.restore_diff?.length === 0 && (
                    <p className={styles.note}>This is the same as what Home Assistant has now.</p>
                  )}
                  {!isCurrent && detail.restore_diff?.length > 0 && (
                    <>
                      <p className={styles.label}>Restoring this would change</p>
                      <pre className={styles.code}>
                        {detail.restore_diff.map((line, n) => (
                          <div key={n} className={lineClass(line)}>{line.startsWith('@@') ? '⋯' : line}</div>
                        ))}
                      </pre>
                      <button
                        className={styles.restoreBtn}
                        onClick={() => setConfirming(v)}
                        disabled={history.isRestoring}
                      >
                        <RotateCcw size={14} /> {history.isRestoring ? 'Restoring…' : 'Restore this version'}
                      </button>
                    </>
                  )}
                  <details open={isCurrent}>
                    <summary className={styles.label}>Full YAML</summary>
                    <pre className={styles.code}>{detail.yaml}</pre>
                  </details>
                </div>
              )}
            </div>
          )
        })}
      </div>

      <ConfirmModal
        open={!!confirming}
        title="Restore this version?"
        body={confirming && (isDeleted
          ? `“${confirming.name}” will be created again in Home Assistant and take effect right away.`
          : `“${confirming.name}” in Home Assistant will go back to the version from ${formatTime(confirming.created_at)}. The current version stays in history, so you can undo this.`)}
        confirmLabel="Restore"
        onConfirm={runRestore}
        onCancel={() => setConfirming(null)}
      />
    </div>
  )
}
