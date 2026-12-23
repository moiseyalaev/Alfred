import { House, MessageCircle, Workflow } from 'lucide-react'
import styles from './Navigation.module.css'

const VIEWS = [
  { id: 'home', label: 'Home', icon: House },
  { id: 'workshop', label: 'Workshop', icon: Workflow, forAdmins: true },
  { id: 'chat', label: 'Chat', icon: MessageCircle },
]

/** Switches between the screens: in the header, or along the bottom of a phone. */
export default function Navigation({ view, onChange, isBottom, isAdmin, problems }) {
  return (
    <nav className={isBottom ? styles.bottom : styles.top} aria-label="Screens">
      {VIEWS.filter(v => isAdmin || !v.forAdmins).map(({ id, label, icon: Icon }) => (
        <button key={id} type="button" className={styles.item} aria-current={view === id ? 'page' : undefined} onClick={() => onChange(id)}>
          <Icon size={isBottom ? 20 : 16} aria-hidden="true" /> {label}
          {id === 'workshop' && problems > 0 && (
            <span className={styles.badge} aria-label={`${problems} with a problem`}>{problems}</span>
          )}
        </button>
      ))}
    </nav>
  )
}
