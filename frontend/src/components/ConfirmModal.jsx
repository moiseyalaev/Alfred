import { useEffect } from 'react'
import styles from './ConfirmModal.module.css'

/**
 * Generic confirmation modal. Renders nothing when `open` is false.
 *
 * Props:
 * - open: boolean
 * - title: string
 * - body: string | ReactNode
 * - confirmLabel: string (default "Confirm")
 * - cancelLabel: string (default "Cancel")
 * - onConfirm(): user clicked confirm
 * - onCancel(): user clicked cancel or hit Esc
 */
export default function ConfirmModal({
  open,
  title,
  body,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  onConfirm,
  onCancel,
}) {
  useEffect(() => {
    if (!open) return
    const onKey = (e) => {
      if (e.key === 'Escape') onCancel()
      if (e.key === 'Enter') onConfirm()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, onCancel, onConfirm])

  if (!open) return null

  return (
    <div className={styles.overlay} onClick={onCancel}>
      <div className={styles.modal} onClick={e => e.stopPropagation()}>
        <h3 className={styles.title}>{title}</h3>
        <div className={styles.body}>{body}</div>
        <div className={styles.actions}>
          <button type="button" className={styles.cancelBtn} onClick={onCancel}>{cancelLabel}</button>
          <button type="button" className={styles.confirmBtn} onClick={onConfirm}>{confirmLabel}</button>
        </div>
      </div>
    </div>
  )
}
