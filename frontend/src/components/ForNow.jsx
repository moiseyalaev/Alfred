import { Blinds, Fan, Lightbulb, LightbulbOff, Lock, Power, Tv } from 'lucide-react'
import styles from './ForNow.module.css'

const ICONS = { cover: Blinds, fan: Fan, lock: Lock, media_player: Tv }

/** What looks off right now, in the color of things that are on, then what is usual around this time. */
export default function ForNow({ rows, onPress }) {
  return (
    <ul className={styles.rows}>
      {rows.map(({ ids, service, kind, name, button, why, is_tip: isTip }) => {
        const Icon = kind === 'light' ? (service === 'turn_off' ? LightbulbOff : Lightbulb) : ICONS[kind] ?? Power
        return (
          <li key={`${service} ${ids.join()}`} className={`${styles.row} ${isTip ? styles.tip : ''}`}>
            <Icon size={20} aria-hidden="true" />
            <span className={styles.text}>{name}<small className={styles.why}>{why}</small></span>
            <button type="button" className={styles.button} aria-label={name} onClick={() => onPress(ids, service)}>{button}</button>
          </li>
        )
      })}
    </ul>
  )
}
