// What the home screen shows for a device someone just switched, until Home Assistant reports it.
// Some report late: a room of Hue lights takes more than a second longer than its lamps.

const PATIENCE_MS = 5000 // after the answer; then what Home Assistant says is shown, whatever it is

const NOT_RUNNING = ['off', 'standby', 'unavailable', 'unknown']
const ENDS = { opening: 'open', closing: 'closed', locking: 'locked', unlocking: 'unlocked' }

/** Whether the device is in the state that was guessed, or already past it. */
function isIn(state, device) {
  if (device.state === state || device.state === ENDS[state]) return true
  if (!['climate', 'media_player'].includes(device.kind)) return false
  // Turned on, a heater says "heat" and a speaker "idle"
  if (state === 'on') return !NOT_RUNNING.includes(device.state)
  if (state === 'off') return NOT_RUNNING.includes(device.state)
  return state === 'paused' ? device.state !== 'playing' : device.state === 'buffering'
}

const isReported = (guess, device) => Boolean(device) && Object.entries(guess).every(([key, value]) =>
  key === 'state' ? isIn(value, device)
    : key === 'level' ? Math.abs(device.level - value) <= 1
    : Math.abs(device[key] - value) <= 1) // a thermostat rounds

/**
 * The devices that a press on `ids` changes: those inside a group too, such as the lamps of a room,
 * and a group whose last lamp goes off. Otherwise the room would go on glowing until they report.
 * `devices`: what is shown now, by id.
 */
export function alsoChanged(ids, guess, devices) {
  const canFollow = (id) => {
    const device = devices[id]
    return device && !['unavailable', 'unknown'].includes(device.state) && (guess.level === undefined || device.dimmable)
  }
  const membersOf = (id) => devices[id]?.members ?? []
  const all = new Set([...ids, ...ids.flatMap(membersOf).filter(canFollow)])
  if (guess.state === 'off') {
    const isOff = (id) => all.has(id) || !canFollow(id) || devices[id].state === 'off'
    for (const id of Object.keys(devices)) {
      const inside = membersOf(id).filter(member => !membersOf(member).length) // a group inside says nothing of its own
      if (canFollow(id) && inside.some(member => all.has(member)) && inside.every(isOff)) all.add(id)
    }
  }
  return [...all]
}

/**
 * `waiting`: by entity id, { guess, answeredAt, isUnknown }. `answeredAt` is null until the
 * backend answers, `isUnknown` when it never did. `devices`: what Home Assistant reported, by id,
 * in the answer to a request sent at `readAt`.
 *
 * Returns the ones still to wait for, and `cameThrough`: what got no answer turned out to be done.
 */
export function settle(waiting, devices, readAt) {
  const entries = Object.entries(waiting)
  const left = entries.filter(([id, { guess, answeredAt }]) =>
    answeredAt === null || (!isReported(guess, devices[id]) && readAt < answeredAt + PATIENCE_MS))
  if (left.length === entries.length) return { waiting, cameThrough: false }
  const unknown = entries.filter(([, w]) => w.isUnknown)
  return {
    waiting: Object.fromEntries(left),
    cameThrough: unknown.length > 0 && unknown.every(([id, { guess }]) => isReported(guess, devices[id])),
  }
}
