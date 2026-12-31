// The garden around the map of the home. The map says nothing about it, so this is only for the look:
// trees where they hide no room, flowers and bushes along the walls, and a path to each door outside.
import { wallsOf } from './mapGeometry.js'

const GREENS = { oak: ['#557048', '#5f764c', '#4d6943'], birch: ['#728551', '#7a8a57'], fir: ['#3f6048', '#47684c'], bush: ['#557549', '#63804f'], flowers: ['#5f7d4f'] }
const SNOWY = { oak: '#b9c4c4', birch: '#c0cac6', fir: '#a3b5b3', bush: '#c3ccd0', flowers: '#c3ccd0' }
const TREES = [['oak', 2.8, 3], ['fir', 1.7, 3.1], ['oak', 2.3, 2.5], ['birch', 1.4, 3], ['oak', 3.1, 3.3], ['birch', 1.3, 2.7], ['fir', 1.5, 2.6]] // with how wide and high
const CLEAR = 2.3 // meters between a tree's crown and the rooms, so that it hides none of them from the usual angle
const FARTHEST = 5.5
const BED = 1.6, BED_DEEP = 0.5

/** The same numbers every time, so that the garden stays as it is. */
function dice(seed) {
  return () => {
    seed = (seed * 1664525 + 1013904223) % 4294967296
    return seed / 4294967296
  }
}

const gapTo = (r, x, y) => Math.hypot(Math.max(r.x - x, 0, x - r.x - r.w), Math.max(r.y - y, 0, y - r.y - r.h))

/** { trees, plants: models as in furniture.js, stones: [{ x, y, r }] }. Only around the lowest floor. */
export function gardenOf(map, floor, isSnowy = false) {
  const rooms = map.rooms.filter(r => r.floor === floor)
  if (floor !== 0 || !rooms.length) return { trees: [], plants: [], stones: [] }
  const roll = dice(rooms.length * 7919)
  const colored = (model) => {
    const green = GREENS[model][Math.floor(roll() * GREENS[model].length)] // also in snow, or everything after it would stand elsewhere
    return isSnowy ? SNOWY[model] : green
  }
  const put = (model, x, y, wide, deep, height, turn = Math.floor(roll() * 4)) => ({ model, x, y, turn, wide, deep, height, bottom: 0, color: colored(model) })
  const isFree = (x, y, gap) => rooms.every(r => gapTo(r, x, y) >= gap)

  const walls = wallsOf(map, floor).filter(w => w.out)
  const at = (wall, along, off) => wall.along === 'x' ? [along, wall.at + wall.out * off] : [wall.at + wall.out * off, along]
  const doors = map.openings.filter(o => o.floor === floor && ['outer_door', 'glass_door'].includes(o.kind))
  const stones = []
  for (const door of doors) {
    const wall = walls.find(w => w.along === door.along && Math.abs(w.at - door.at) < 0.01 && w.from <= door.start + 0.01 && w.to >= door.end - 0.01)
    if (!wall) continue
    const middle = (door.start + door.end) / 2
    let count = 0
    for (let off = 0.5; off < 8 && count < 5; off += 0.62) {
      const [x, y] = at(wall, middle + (roll() - 0.5) * 0.14, off)
      if (!isFree(x, y, 0.3)) continue // still on the porch
      stones.push({ x, y, r: 0.21 + roll() * 0.05 })
      count++
    }
  }
  const isOffPath = (x, y, gap) => stones.every(s => Math.hypot(s.x - x, s.y - y) > gap)

  const plants = []
  for (const wall of walls) {
    const count = Math.floor((wall.to - wall.from - 0.6) / 2.1), step = (wall.to - wall.from) / count
    for (let i = 0; i < count; i++) {
      const middle = wall.from + (i + 0.5) * step, isBed = roll() < 0.55
      const [x, y] = at(wall, middle, 0.5)
      const isDoor = doors.some(d => d.along === wall.along && Math.abs(d.at - wall.at) < 0.01 && d.start < middle + 1 && d.end > middle - 1)
      const ends = [middle - 0.75, middle + 0.75].map(m => at(wall, m, 0.5))
      if (isDoor || roll() < 0.2 || !ends.every(([a, b]) => isFree(a, b, 0.4) && isOffPath(a, b, 0.7))) continue
      const turn = wall.along === 'x' ? 0 : 1
      if (isBed) plants.push(put('flowers', x, y, BED, BED_DEEP, undefined, turn))
      else plants.push(...[-0.45, 0.45].map(off => put('bush', ...at(wall, middle + off, 0.55), 0.85, 0.6, 0.45 + roll() * 0.2, turn)))
    }
  }

  const left = Math.min(...rooms.map(r => r.x)), top = Math.min(...rooms.map(r => r.y))
  const right = Math.max(...rooms.map(r => r.x + r.w)), bottom = Math.max(...rooms.map(r => r.y + r.h))
  const trees = [], most = Math.min(16, Math.round((right - left + bottom - top) * 0.55))
  for (let i = 0; i < 400 && trees.length < most; i++) {
    const [model, wide, height] = TREES[trees.length % TREES.length], reach = wide / 2
    const x = left - FARTHEST + roll() * (right - left + 2 * FARTHEST), y = top - FARTHEST + roll() * (bottom - top + 2 * FARTHEST)
    if (isFree(x, y, CLEAR + reach) && isOffPath(x, y, reach + 0.6) && trees.every(t => Math.hypot(t.x - x, t.y - y) > (t.wide + wide) / 2 + 0.7)) trees.push(put(model, x, y, wide, wide, height))
  }
  return { trees, plants, stones }
}

/** Whether a tree stands between the viewer and the rooms. Seen from low down, even one far away does. */
export function hidesRoom({ x, y, wide, height }, rooms, { angle, tilt }) {
  const behind = Math.min(12, height / Math.tan(Math.max(0.05, tilt)))
  for (let far = 0; far <= behind; far += 0.4) {
    if (rooms.some(r => gapTo(r, x - Math.sin(angle) * far, y - Math.cos(angle) * far) < wide * 0.35 * (1 - far / behind / 2))) return true
  }
  return false
}
