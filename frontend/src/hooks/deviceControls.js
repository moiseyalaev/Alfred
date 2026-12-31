// What a device's control says and does: text for its state, and the Home Assistant service behind it.

const degrees = (value) => `${Math.round(value * 10) / 10}°`
const capitalized = (text) => text.charAt(0).toUpperCase() + text.slice(1).replaceAll('_', ' ')

export const isOffline = (device) => device.state === 'unavailable' || device.state === 'unknown'
const isOpen = (device) => ['open', 'opening'].includes(device.state)

/** Whether it is worth noticing: a light that is on, a door that is open. */
export function isActive(device) {
  if (isOffline(device)) return false
  if (device.kind === 'lock') return device.state !== 'locked'
  if (device.kind === 'cover' || device.kind === 'valve') return device.state !== 'closed' // nor while it is closing
  if (device.kind === 'media_player') return device.state === 'playing'
  return device.state !== 'off'
}

/** Covers that let someone in, unlike blinds. */
export const isEntry = (device) =>
  device.kind === 'lock' || (device.kind === 'cover' && ['garage', 'door', 'gate'].includes(device.device_class))

export function stateText(device) {
  if (isOffline(device)) return 'Not responding'
  const { kind, state, level } = device
  if (kind === 'light' || kind === 'fan') return state === 'off' ? 'Off' : level ? `${level}%` : 'On'
  if (kind === 'cover' || kind === 'valve') {
    return state === 'open' && level !== null && level < 100 ? `${level}% open` : capitalized(state)
  }
  if (kind === 'climate') {
    const now = device.temperature === null ? '' : `${degrees(device.temperature)} now`
    if (state === 'off') return now ? `${now}, off` : 'Off'
    const verb = { heat: 'heating to', cool: 'cooling to' }[state] ?? 'set to'
    const target = device.target === null ? capitalized(state) : `${verb} ${degrees(device.target)}`
    return now ? `${now}, ${target}` : capitalized(target)
  }
  if (kind === 'media_player' && state === 'playing') return device.title ? `Playing ${device.title}` : 'Playing'
  return capitalized(state)
}

/** Devices with an on/off switch. The others get a button that says what it does. */
export const isSwitch = (device) => ['light', 'switch', 'fan', 'humidifier'].includes(device.kind)

export const powerService = (device) => device.state === 'off' ? 'turn_on' : 'turn_off'

/** The button of a device without a switch: { label, service }. */
export function buttonOf(device) {
  const { kind, state } = device
  if (kind === 'lock') return state === 'locked' ? { label: 'Unlock', service: 'unlock' } : { label: 'Lock', service: 'lock' }
  if (kind === 'cover' || kind === 'valve') {
    return isOpen(device) ? { label: 'Close', service: `close_${kind}` } : { label: 'Open', service: `open_${kind}` }
  }
  if (kind === 'media_player') {
    if (state === 'playing') return { label: 'Pause', service: 'media_pause' }
    if (state === 'paused') return { label: 'Play', service: 'media_play' }
    if (state !== 'off' && state !== 'standby') return { label: 'Turn off', service: 'turn_off' }
  }
  return { label: 'Turn on', service: 'turn_on' }
}

/**
 * The state to show at once, until Home Assistant reports the real one. A door, a lock or blinds
 * are only on their way: they must not look closed before they are.
 */
export function expectedState(service, data) {
  if (service === 'turn_on') return { state: 'on', ...(data.brightness_pct && { level: data.brightness_pct }) }
  if (service === 'turn_off') return { state: 'off' }
  if (service === 'set_temperature') return { target: data.temperature }
  if (service === 'media_play') return { state: 'playing' }
  if (service === 'media_pause') return { state: 'paused' }
  if (service.startsWith('open_')) return { state: 'opening' }
  if (service.startsWith('close_')) return { state: 'closing' }
  if (service === 'lock') return { state: 'locking' }
  if (service === 'unlock') return { state: 'unlocking' }
  return {}
}

/** The device's name inside its room: "Living Room Ceiling" is just "Ceiling" there. */
export function nameIn(room, name) {
  const short = name.toLowerCase().startsWith(`${room.toLowerCase()} `) ? name.slice(room.length + 1) : name
  return capitalizedFirst(short)
}

const capitalizedFirst = (text) => text.charAt(0).toUpperCase() + text.slice(1)

/** How the whole home is doing, for the top of the screen. */
export function summarize(rooms) {
  const devices = rooms.flatMap(r => r.devices)
  const lights = devices.filter(d => d.kind === 'light' && isActive(d)).length
  const entries = devices.filter(isEntry)
  const open = entries.filter(isActive)
  const warmth = rooms.map(r => r.temperature).filter(t => t !== null)
  return {
    lights: lights === 0 ? 'Lights off' : `${lights} light${lights > 1 ? 's' : ''} on`,
    isLit: lights > 0,
    doors: entries.length === 0 ? null
      : open.length === 0 ? 'All locked'
      : open.length === 1 ? `${open[0].name} ${open[0].kind === 'lock' ? 'unlocked' : 'open'}`
      : `${open.length} doors open`,
    isOpen: open.length > 0,
    warmth: warmth.length ? `${Math.round(warmth.reduce((a, b) => a + b, 0) / warmth.length)}° inside` : null,
  }
}

/** The room a scene belongs to: Home Assistant's, else the one its name starts with, else ''. */
export function roomOfScene(scene, rooms) {
  if (scene.room) return scene.room
  const name = scene.name.toLowerCase()
  const found = rooms.filter(r => r.name && name.startsWith(`${r.name.toLowerCase()} `))
  return found.sort((a, b) => b.name.length - a.name.length)[0]?.name ?? ''
}

/** The rows for now that a device still needs. Leaves out at once what someone just did. */
export function stillToDo(rows, rooms) {
  const states = Object.fromEntries(rooms.flatMap(r => r.devices).map(d => [d.id, d.state]))
  return rows.filter(row => row.ids.some(id => states[id] !== row.state))
}
