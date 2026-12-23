import styles from './AlfredFace.module.css'

/** Alfred the butler. While he works he looks around, blinks, twitches his moustache and tips his hat. */
export default function AlfredFace({ isWorking }) {
  return (
    <svg
      viewBox="0 0 40 40"
      className={`${styles.face} ${isWorking ? styles.working : ''}`}
      aria-hidden="true"
    >
      <circle cx="20" cy="20" r="20" className={styles.backdrop} />
      <path d="M8.5 36.4a14 14 0 0 1 23 0A20 20 0 0 1 8.5 36.4Z" className={styles.dark} />
      <path d="M16.5 31 20 37l3.5-6Z" className={styles.shirt} />
      <circle cx="20" cy="21" r="10.5" className={styles.skin} />

      <g className={styles.eyes}>
        <ellipse cx="15.8" cy="20" rx="1.4" ry="1.7" className={styles.dark} />
        <ellipse cx="24.2" cy="20" rx="1.4" ry="1.7" className={styles.dark} />
      </g>
      <circle cx="24.2" cy="20" r="3.9" className={styles.monocle} />
      <path d="M27.8 21.8q1.8 4 .4 8" className={styles.chain} />

      <path
        d="M20 25.2c-1.4-1.5-4-1.3-5 .2-.7 1-1.9 1-2.7.4.4 2.2 2.5 3 4.4 2.6 1.5-.3 2.7-1.2 3.3-2 .6.8 1.8 1.7 3.3 2 1.9.4 4-.4 4.4-2.6-.8.6-2 .6-2.7-.4-1-1.5-3.6-1.7-5-.2Z"
        className={`${styles.dark} ${styles.moustache}`}
      />
      <path d="m20 33-4-2.2v4.4Zm0 0 4-2.2v4.4Z" className={styles.bowTie} />

      <g className={styles.hat}>
        <path d="M11.5 13.5C11.5 6.5 15 3.5 20 3.5s8.5 3 8.5 10Z" className={styles.dark} />
        <path d="M11.5 11h17v2.5h-17Z" className={styles.band} />
        <rect x="7.5" y="12.8" width="25" height="2.6" rx="1.3" className={styles.dark} />
      </g>
    </svg>
  )
}
