import { CircleDollarSign, History, Lightbulb, Lock, LockOpen, RotateCcw, Thermometer, UserRound, Volume2, VolumeX } from 'lucide-react'
import AlfredFace from './AlfredFace'
import styles from './Header.module.css'

export default function Header({ onReset, onOpenHistory, onOpenSpending, onOpenProfile, isAdmin, voiceEnabled, onToggleVoice, hasRecognition, summary, navigation }) {
  return (
    <header className={styles.header}>
      <div className={styles.left}>
        <div className={styles.logo}>
          <AlfredFace />
        </div>
        <h1 className={styles.title}>Alfred</h1>
        {navigation}
      </div>
      {summary && (
        <div className={styles.summary}>
          <span className={summary.isLit ? styles.lit : ''}><Lightbulb size={15} aria-hidden="true" /> <span>{summary.lights}</span></span>
          {summary.doors && (
            <span className={summary.isOpen ? styles.open : styles.safe}>
              {summary.isOpen ? <LockOpen size={15} aria-hidden="true" /> : <Lock size={15} aria-hidden="true" />} <span>{summary.doors}</span>
            </span>
          )}
          {summary.warmth && <span className={styles.warmth}><Thermometer size={15} aria-hidden="true" /> <span>{summary.warmth}</span></span>}
        </div>
      )}
      <div className={styles.actions}>
        {hasRecognition && (
          <button
            className={`${styles.btn} ${voiceEnabled ? styles.active : ''}`}
            onClick={onToggleVoice}
            title={voiceEnabled ? 'Disable voice output' : 'Enable voice output'}
          >
            {voiceEnabled ? <Volume2 size={16} /> : <VolumeX size={16} />}
          </button>
        )}
        {isAdmin && (
          <>
            <button className={styles.btn} onClick={onOpenSpending} title="API spending">
              <CircleDollarSign size={16} />
            </button>
            <button className={styles.btn} onClick={onOpenHistory} title="Version history">
              <History size={16} />
            </button>
          </>
        )}
        {onReset && (
          <button className={styles.btn} onClick={onReset} title="New conversation">
            <RotateCcw size={16} />
          </button>
        )}
        <button className={styles.btn} onClick={onOpenProfile} title="Your profile">
          <UserRound size={16} />
        </button>
      </div>
    </header>
  )
}
