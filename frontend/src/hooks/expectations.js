// What the home screen shows for a device someone just switched, until Home Assistant reports it.
// Some report late: a room of Hue lights takes more than a second longer than its lamps.

const PATIENCE_MS = 5000 // after the answer; then what Home Assistant says is shown, whatever it is

const isReported = (guess, device) => Boolean(device) && Object.entries(guess).every(([key, value]) =>
  key === 'level' ? Math.abs(device.level - value) <= 1 : device[key] === value)

/**
 * Whether to go on showing the guess after the answer. Never for a lock, which must not look
 * locked before it is, nor where the guess is only roughly right, such as for a speaker.
 */
export const canWait = (id, guess) => /^(light|switch|fan|humidifier)\./.test(id) || 'target' in guess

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
