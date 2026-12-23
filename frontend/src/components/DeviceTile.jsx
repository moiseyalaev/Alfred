import { isActive, isOffline, isSwitch, powerService, stateText } from '../hooks/deviceControls'
import useSettled from '../hooks/useSettled'
import DeviceRow, { DeviceIcon } from './DeviceRow'
import styles from './DeviceTile.module.css'

/** One device on a phone: a tap anywhere on it turns it on or off. What needs more gets a row of its own. */
export default function DeviceTile({ device, name, onPress }) {
  const [level, setLevel] = useSettled(
    device.level ?? 100, brightness => onPress([device.id], 'turn_on', { brightness_pct: brightness }), 300)
  if (!isSwitch(device) || !device.may_use || isOffline(device)) {
    return <div className={styles.wide}><DeviceRow device={device} name={name} onPress={onPress} /></div>
  }
  const isOn = isActive(device)
  return (
    <div className={`${styles.tile} ${isOn ? styles.on : ''}`}>
      <button type="button" role="switch" aria-checked={isOn} aria-label={name} className={styles.press} onClick={() => onPress([device.id], powerService(device))}>
        <DeviceIcon device={device} className={styles.icon} />
        <span className={styles.text}>
          <span className={styles.name}>{name}</span>
          <span className={styles.state}>{stateText(isOn && device.level !== null ? { ...device, level } : device)}</span>
        </span>
      </button>
      {device.dimmable && isOn && (
        <input
          type="range" min="1" max="100" value={level} onChange={e => setLevel(Number(e.target.value))}
          className={styles.dimmer} aria-label={`${name}: brightness`}
        />
      )}
    </div>
  )
}
