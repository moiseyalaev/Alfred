import { useEffect, useRef, useState } from 'react'
import { CircleDollarSign, History, RotateCcw, UserRound, Volume2, VolumeX } from 'lucide-react'
import AlfredFace from './AlfredFace'
import styles from './AlfredMenu.module.css'

/** Alfred's face, which opens the menu. On a phone it floats over the screen instead of taking a bar. */
export default function AlfredMenu({ isFloating, userName, isAdmin, hasVoice, isVoiceOn, onToggleVoice, onReset, onOpenSpending, onOpenHistory, onOpenProfile }) {
  const [isOpen, setIsOpen] = useState(false)
  const ref = useRef(null)
  const button = useRef(null)

  useEffect(() => {
    if (!isOpen) return
    const onPointer = (e) => { if (!ref.current.contains(e.target)) setIsOpen(false) }
    const onKey = (e) => {
      if (e.key !== 'Escape') return
      setIsOpen(false)
      button.current.focus()
    }
    document.addEventListener('pointerdown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [isOpen])

  const items = [
    onReset && { icon: RotateCcw, label: 'New conversation', onPick: onReset },
    { icon: UserRound, label: 'Your profile', detail: userName, onPick: onOpenProfile },
    isAdmin && { icon: CircleDollarSign, label: 'API spending', onPick: onOpenSpending },
    isAdmin && { icon: History, label: 'Version history', onPick: onOpenHistory },
    hasVoice && { icon: isVoiceOn ? Volume2 : VolumeX, label: 'Read replies aloud', detail: isVoiceOn ? 'On' : 'Off', isOn: isVoiceOn, onPick: onToggleVoice },
  ].filter(Boolean)

  return (
    <div ref={ref} className={`${styles.menu} ${isFloating ? styles.floating : ''}`}>
      <button ref={button} type="button" className={styles.face} aria-label="Alfred's menu" aria-expanded={isOpen} onClick={() => setIsOpen(!isOpen)}>
        <AlfredFace />
      </button>
      {isOpen && (
        <ul className={styles.items}>
          {items.map(({ icon: Icon, label, detail, isOn, onPick }) => (
            <li key={label}>
              <button
                type="button"
                className={styles.item}
                aria-pressed={isOn}
                onClick={() => {
                  setIsOpen(false)
                  onPick()
                }}
              >
                <Icon size={18} aria-hidden="true" /> <span>{label}</span> {detail && <small>{detail}</small>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
