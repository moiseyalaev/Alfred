import { lazy, Suspense } from 'react'
import House from './House'
import styles from './HomeMap.module.css'

// Only for those who use it. After an update an open page may ask for a file that is gone
const Gone = () => <p className={styles.empty}>Reload the page to see the map.</p>
const load = (file) => lazy(() => file().catch(() => ({ default: Gone })))
const HomeMap = load(() => import('./HomeMap'))
const MapPanel = load(() => import('./MapPanel'))

/** The picture of the home: the drawn house, or the map of the real one, which is for admins. */
export default function HomePicture({ home, isAdmin, ...rest }) {
  if (!isAdmin) return <House {...rest} />
  return (
    <div className={styles.picture}>
      {!home.isOn ? <House {...rest} /> : home.map ? <Suspense><HomeMap home={home} {...rest} /></Suspense>
        : home.map === null && <p className={styles.empty}>Your home’s map will be here.</p>}
      <div className={styles.switch}>
        <div className={styles.group} role="group" aria-label="How to show the home">
          {[['house', 'House'], ['map', 'Map']].map(([id, label]) => (
            <button key={id} type="button" aria-pressed={home.picture === id} onClick={() => home.choosePicture(id)}>{label}</button>
          ))}
        </div>
      </div>
    </div>
  )
}

/** What belongs next to the map. */
export const AboutMap = (props) => <Suspense><MapPanel {...props} /></Suspense>
