// The pictures on the floors and ground of the map, worked out here instead of drawn on a canvas. Safari and
// Home Assistant's Mac app change pixels that are read from a canvas, against tracking, and that showed as colored specks.

/** A square of `size` pixels, each as [shade from 0 to 1, how solid]. */
function pixels(size, at) {
  const data = new Uint8Array(size * size * 4)
  for (let i = 0; i < size * size; i++) {
    const [shade, solid] = at(i % size, Math.floor(i / size))
    data.fill(shade * 255, i * 4, i * 4 + 3)
    data[i * 4 + 3] = Math.max(0, Math.min(1, solid)) * 255 + Math.random() // no visible steps in a slow fade
  }
  return { data, size }
}

/** 1.6 m of floor, as shades of white, so that the material gives it its color. */
export function floorPixels(surface) {
  const size = 512
  const data = new Uint8Array(size * size * 4).fill(255)
  const paint = (x, y, w, h, [r, g, b], solid) => {
    for (let row = Math.floor(y); row < y + h; row++) for (let column = Math.floor(x); column < x + w; column++) {
      const i = (row % size * size + column % size) * 4
      ;[r, g, b].forEach((c, k) => { data[i + k] += (c - data[i + k]) * solid })
    }
  }
  if (surface === 'carpet') for (let i = 0; i < 40000; i++) paint(Math.random() * size, Math.random() * size, 2, 2, [0, 0, 0], Math.random() * 0.07)
  if (surface === 'wood') [0.03, 0.12, 0.06, 0.15, 0, 0.1, 0.05, 0.13].forEach((dark, row) => {
    const plank = row * 64
    paint(0, plank, size, 64, [60, 35, 10], dark)
    for (let i = 0; i < 26; i++) paint(Math.random() * size, plank + Math.floor(Math.random() * 62), 80 + Math.random() * 240, 1, [60, 35, 10], Math.random() * 0.09) // the grain
    paint(0, plank, size, 2, [30, 18, 8], 0.4)
    paint((row * 194) % size, plank, 2, 64, [30, 18, 8], 0.4)
  })
  if (surface === 'tile') for (const at of [0, 256]) {
    paint(at, 0, 3, size, [20, 30, 40], 0.3)
    paint(0, at, size, 3, [20, 30, 40], 0.3)
  }
  return { data, size }
}

/** The soft shadow where furniture meets the floor. The furniture itself is 40 of the 64 pixels wide. */
export const CONTACT = 12 / 40 // how far the picture goes beyond the furniture on each side
export function contactPixels() {
  const rise = at => 1 / (1 + Math.exp(-at / 3.5))
  const soft = at => rise(at - 11.5) * rise(51.5 - at)
  return pixels(64, (x, y) => [0, 0.6 * soft(x) * soft(y)])
}

/** What lies between `stops`, which are [where, how much]. */
function between(stops, at) {
  const next = stops.findIndex(([where]) => where >= at)
  if (next <= 0) return stops.at(next)[1]
  const [[x0, a], [x1, b]] = [stops[next - 1], stops[next]]
  return a + (b - a) * (at - x0) / (x1 - x0)
}

/** The shadow along a wall, across its thickness. */
export const cornerPixels = () => pixels(64, (x, y) => [0, between([[0, 0], [0.3, 0.14], [0.42, 0.42], [0.58, 0.42], [0.7, 0.14], [1, 0]], y / 63)])

/** White that fades outwards: a lamp's light, or how the garden ends. */
export const glowPixels = (stops) => pixels(128, (x, y) => [1, between(stops, Math.min(1, Math.hypot(x - 63.5, y - 63.5) / 63.5))])
