import styles from './UpdateBanner.module.css'

/** Alfred was updated while this page was open. The person picks the moment, so nothing they typed is lost. */
export default function UpdateBanner() {
  return (
    <div className={styles.banner} role="status">
      <span className={styles.text}>Alfred was updated.</span>
      <button type="button" className={styles.reload} onClick={() => window.location.reload()}>Reload</button>
    </div>
  )
}
