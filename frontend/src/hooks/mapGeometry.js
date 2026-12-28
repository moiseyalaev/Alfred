// The map of the home, in meters: x grows to the right, y down, z up. backend/house_map.py has the format.
const WALL = 0.14
const SILL = 0.75
const GLASS_TOP = 1.75
export const TOP = 1.3 // of a wall that is seen from the side
const LOWEST = 0.3, HIGHEST = 1.9

const isNear = (a, b) => Math.abs(a - b) < 0.006
const cm = (value) => Math.round(value * 100) / 100
export const isSameName = (a, b) => (a ?? '').toLowerCase() === (b ?? '').toLowerCase()

export const roomAt = (map, floor, x, y) =>
  map.rooms.find(r => r.floor === floor && x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h)

/** Every straight piece of wall: { along: 'x' | 'y', at, from, to, out: which way is outside, 0 for inner walls }. */
export function wallsOf(map, floor) {
  const rooms = map.rooms.filter(r => r.floor === floor && !r.is_outside)
  const walls = []
  for (const along of ['x', 'y']) {
    const [p, pl, q, ql] = along === 'x' ? ['x', 'w', 'y', 'h'] : ['y', 'h', 'x', 'w']
    const cuts = [...new Set(rooms.flatMap(r => [cm(r[p]), cm(r[p] + r[pl])]))].sort((a, b) => a - b)
    for (const at of new Set(rooms.flatMap(r => [cm(r[q]), cm(r[q] + r[ql])]))) {
      let last = null
      cuts.slice(1).forEach((to, i) => {
        const from = cuts[i], middle = (from + to) / 2
        const covers = r => r[p] < middle && r[p] + r[pl] > middle
        const before = rooms.find(r => covers(r) && isNear(r[q] + r[ql], at))
        const after = rooms.find(r => covers(r) && isNear(r[q], at))
        if ((!before && !after) || before?.name === after?.name) { // parts of one room have no wall between them
          last = null
          return
        }
        const out = before && after ? 0 : before ? 1 : -1
        if (last?.out === out && last.to === from) last.to = to
        else walls.push(last = { along, at, from, to, out })
      })
    }
  }
  return walls
}

/**
 * How high to draw each wall, so that none hides a room: low between the viewer and the rooms, high behind them.
 * `view` has the angle and tilt of the camera. Between two rooms, only what hides one of `chosen` gets lower.
 */
export function wallTops(map, floor, walls, { angle, tilt }, chosen = []) {
  const slant = Math.min(1, Math.cos(tilt) / 0.58) // from straight above, no wall hides anything
  const open = map.rooms.filter(r => r.floor === floor && chosen.includes(r.name))
  return walls.map(({ along, at, from, to, out }) => {
    const toViewer = (along === 'x' ? Math.cos(angle) : Math.sin(angle)) * slant
    let top = TOP - toViewer * out * 1.5
    if (!out) {
      const [p, pl, q, ql] = along === 'x' ? ['x', 'w', 'y', 'h'] : ['y', 'h', 'x', 'w']
      const hides = open.some(r => r[p] < to - 0.01 && r[p] + r[pl] > from + 0.01 && isNear(toViewer > 0 ? r[q] + r[ql] : r[q], at))
      top = 1.15 - (hides ? Math.abs(toViewer) * 1.3 : 0)
    }
    return Math.round(Math.max(LOWEST, Math.min(HIGHEST, top)) * 20) / 20 // in steps, to draw them anew less often
  })
}

/** The boxes of the walls. `tops` are the heights from `wallTops`; without them, all are the same. */
export function wallBoxes(map, floor, walls, tops) {
  const boxes = []
  for (const [i, wall] of walls.entries()) {
    const { along, at } = wall, top = tops?.[i] ?? TOP, isLow = top < TOP - 0.1
    // Walls along x fill the corners, so that no two boxes share a face there
    const end = along === 'x' ? WALL / 2 : -WALL / 2
    const from = wall.from - end, to = wall.to + end
    const add = (a, b, z0, z1, kind) => {
      if (b - a < 0.01 || z1 - z0 < 0.01) return
      const t = kind === 'wall' ? WALL / 2 : 0.04
      boxes.push(along === 'x' ? { x0: a, x1: b, y0: at - t, y1: at + t, z0, z1, kind, along, isLow } : { x0: at - t, x1: at + t, y0: a, y1: b, z0, z1, kind, along, isLow })
    }
    const holes = map.openings.filter(o => o.floor === floor && o.along === along && isNear(o.at, at) && o.start >= wall.from - 0.006 && o.end <= wall.to + 0.006)
      .sort((a, b) => a.start - b.start)
    let start = from
    for (const hole of holes) {
      add(start, hole.start, 0, top, 'wall')
      if (hole.kind === 'window') {
        add(hole.start, hole.end, 0, Math.min(SILL, top), 'wall')
        add(hole.start, hole.end, SILL, Math.min(GLASS_TOP, top), 'glass')
        add(hole.start, hole.end, GLASS_TOP, top, 'wall')
      } else if (hole.kind === 'counter') add(hole.start, hole.end, 0, Math.min(0.9, top), 'wall')
      else if (hole.kind !== 'door') add(hole.start, hole.end, 0, top, hole.kind === 'glass_door' ? 'glass' : 'door')
      start = hole.end
    }
    add(start, to, 0, top, 'wall')
  }
  return boxes
}

/** Where a room's name covers the fewest pins: the middle, unless something stands there. */
export function namePlace(room, pins, project) {
  let best = null
  for (const [across, down] of [[0.5, 0.6], [0.5, 0.35], [0.5, 0.85], [0.3, 0.5], [0.7, 0.5], [0.28, 0.8], [0.72, 0.8], [0.28, 0.25], [0.72, 0.25]]) {
    const [x, y] = project(room.x + room.w * across, room.y + room.h * down)
    const space = Math.min(60, ...pins.map(([px, py]) => Math.max(Math.abs(px - x) * 0.55, Math.abs(py - y) * 1.5)))
    if (!best || space > best.space + 6) best = { x, y, space }
  }
  return best
}

const round = (value) => Math.round(value * 20) / 20 // to 5 cm
const clamp = (value, low, high) => Math.max(low, Math.min(high, value))
const SMALLEST = 1

/** The four sides of a room that can be dragged. */
export const sidesOf = (room) => [
  { along: 'y', at: room.x, from: room.y, to: room.y + room.h }, { along: 'y', at: room.x + room.w, from: room.y, to: room.y + room.h },
  { along: 'x', at: room.y, from: room.x, to: room.x + room.w }, { along: 'x', at: room.y + room.h, from: room.x, to: room.x + room.w },
]

/**
 * The map after a wall was pushed by some meters. The rooms on both sides change, so that no gap opens up,
 * and doors, furniture and devices stay in their rooms.
 */
export function pushWall(map, floor, { along, at, from, to }, by) {
  const [p, pl, q, ql] = along === 'x' ? ['x', 'w', 'y', 'h'] : ['y', 'h', 'x', 'w']
  const here = map.rooms.filter(r => r.floor === floor)
  const isAt = value => Math.abs(value - at) < 0.01
  let moved = [] // every room along this straight wall
  for (let before = -1; before !== moved.length;) {
    before = moved.length
    moved = here.filter(r => (isAt(r[q]) || isAt(r[q] + r[ql])) && r[p] < to - 0.01 && r[p] + r[pl] > from + 0.01)
    from = Math.min(from, ...moved.map(r => r[p]))
    to = Math.max(to, ...moved.map(r => r[p] + r[pl]))
  }
  // A small closet can be narrower already, and then it only can't shrink further
  const smallest = r => Math.min(SMALLEST, r[ql])
  const low = Math.max(-Infinity, ...moved.filter(r => isAt(r[q] + r[ql])).map(r => r[q] + smallest(r)))
  const high = Math.min(Infinity, ...moved.filter(r => isAt(r[q])).map(r => r[q] + r[ql] - smallest(r)))
  const next = round(clamp(at + by, low, high))
  const change = next - at
  if (Math.abs(change) < 0.01) return map

  const after = new Map(moved.map(r => [r, isAt(r[q]) ? { ...r, [q]: next, [ql]: cm(r[q] + r[ql] - next) } : { ...r, [ql]: cm(next - r[q]) }]))
  const roomOf = (x, y) => roomAt({ rooms: moved }, floor, x, y)
  const openings = map.openings.map(o => {
    if (o.floor !== floor) return o
    if (o.along === along) return isAt(o.at) && o.start >= from - 0.01 && o.end <= to + 0.01 ? { ...o, at: next } : o
    const room = moved.find(r => (Math.abs(o.at - r[p]) < 0.01 || Math.abs(o.at - r[p] - r[pl]) < 0.01) && o.start >= r[q] - 0.01 && o.end <= r[q] + r[ql] + 0.01)
    if (!room) return o
    const first = after.get(room)[q], space = after.get(room)[ql]
    const width = Math.min(o.end - o.start, space), start = clamp(o.start, first, first + space - width)
    return { ...o, start: cm(start), end: cm(start + width) }
  })
  const furniture = map.furniture.map(t => {
    const room = t.floor === floor && roomOf(t.x + t.w / 2, t.y + t.h / 2)
    if (!room) return t
    const gap = isAt(room[q]) ? t[q] - at : at - t[q] - t[ql]
    const now = after.get(room)
    const moveTo = gap < 0.9 ? t[q] + change : clamp(t[q], now[q] + 0.1, Math.max(now[q] + 0.1, now[q] + now[ql] - t[ql] - 0.1))
    return { ...t, [q]: cm(moveTo) }
  })
  const spots = Object.fromEntries(Object.entries(map.spots).map(([id, s]) => {
    const room = s.floor === floor && roomOf(s.x, s.y)
    if (!room) return [id, s]
    const now = after.get(room), edge = Math.min(0.2, now[ql] / 2)
    return [id, { ...s, [q]: clamp(s[q], now[q] + edge, now[q] + now[ql] - edge) }]
  }))
  return { ...map, rooms: map.rooms.map(r => after.get(r) ?? r), openings, furniture, spots }
}

/** Meters as people in the US measure them: 17′ 1″. */
export function inFeet(meters) {
  const inches = Math.round(meters / 0.0254)
  return `${Math.floor(inches / 12)}′ ${inches % 12}″`
}

/** What someone typed, in meters: 17' 1", 17 ft, 17.5 or 5.2 m. Null if it is no length. */
export function toMeters(text) {
  const parts = text.trim().toLowerCase().match(/^([\d.]+)\s*(m|meters?|'|′|ft|feet)?\s*(?:([\d.]+)\s*("|″|in|inches)?)?$/)
  if (!parts) return null
  const value = parts[2]?.startsWith('m') ? Number(parts[1]) : (Number(parts[1]) * 12 + Number(parts[3] ?? 0)) * 0.0254
  return value >= SMALLEST && value < 40 ? value : null
}

/** The labels `{ text, x, y }` that fit, the first ones before the others. `letter` is about the width of one. */
export function withoutOverlaps(labels, letter) {
  const kept = []
  for (const label of labels) {
    const isFree = kept.every(k => Math.abs(k.x - label.x) > (k.text.length + label.text.length) / 2 * letter || Math.abs(k.y - label.y) > 14)
    if (isFree) kept.push(label)
  }
  return kept
}
