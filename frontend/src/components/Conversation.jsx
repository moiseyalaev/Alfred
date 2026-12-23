import { X } from 'lucide-react'
import styles from './HomeView.module.css'

/** What was asked on the home screen last, and Alfred's answer. */
export default function Conversation({ talk, onOpenChat, onClose }) {
  return (
    <section className={styles.talk} aria-label="Alfred">
      <div className={styles.talkHeader}>
        <h2 className={styles.heading}>Alfred</h2>
        <button type="button" className={styles.link} onClick={onOpenChat}>Open the chat</button>
        <button type="button" className={styles.close} onClick={onClose} aria-label="Close"><X size={18} /></button>
      </div>
      {talk}
    </section>
  )
}
