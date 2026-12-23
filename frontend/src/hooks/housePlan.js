// Turns Home Assistant's rooms into a drawing of a house: which floor each room is on, how wide it
// is and what stands in it. Floors come from Home Assistant when it knows them, else from the names.

const KINDS = [
  ['garage', /garage|carport/],
  ['outside', /outside|outdoor|garden|yard|porch|patio|balcony|terrace|deck|driveway|pool/],
  ['bath', /bath|shower|toilet|wc|restroom|powder/],
  ['laundry', /laundry|utility/],
  ['bedroom', /bed|nursery|kid|child|guest/],
  ['study', /office|study|desk|work|library/],
  ['kitchen', /kitchen|pantry/],
  ['dining', /dining|breakfast/],
  ['hall', /hall|entr|foyer|corridor|stair|landing|lobby|front door/],
  ['living', /living|lounge|family|tv|media|cinema|den\b|sitting/],
]
const UPSTAIRS = new Set(['bedroom', 'bath', 'study'])
const WIDTHS = { living: 1.35, bedroom: 1.25, kitchen: 1.1, hall: 0.8, bath: 0.8, laundry: 0.8 }

export const ROW = 170
const ROOF = 118
const WALL = 10

export function kindOf(name) {
  const text = name.toLowerCase()
  if (!text) return 'attic'
  return KINDS.find(([, words]) => words.test(text))?.[0] ?? 'other'
}

function levelsOf(rooms) {
  if (rooms.some(r => r.room.floor !== null)) return rooms.map(r => r.room.floor ?? 0)
  const guess = rooms.map(r => /basement|cellar/i.test(r.room.name) ? -1
    : UPSTAIRS.has(r.kind) || /attic|loft|upstairs/i.test(r.room.name) ? 1 : 0)
  // Without anything downstairs it is a flat
  return guess.includes(0) ? guess : guess.map(level => Math.min(level, 0))
}

/** One floor's rooms as rows of about the same length, so that none gets too narrow to tap. */
function inRows(rooms, perRow) {
  const count = Math.ceil(rooms.length / perRow)
  return Array.from({ length: count }, (_, i) => rooms.slice(
    Math.round(i * rooms.length / count), Math.round((i + 1) * rooms.length / count)))
}

/**
 * Where everything goes, in the drawing's own units:
 * { width, height, ground, house: { x, y, w, h }, rooms: [{ room, kind, x, y, w, h }] }.
 * `ground` is the height of the lawn; a basement lies below it.
 */
export default function housePlan(allRooms, isNarrow = false) {
  const all = allRooms.map(room => ({ room, kind: kindOf(room.name) }))
  const attic = all.find(r => r.kind === 'attic')
  const beside = all.filter(r => r.kind === 'garage' || r.kind === 'outside')
  const inside = all.filter(r => r !== attic && !beside.includes(r))

  const levels = levelsOf(inside)
  const rows = [...new Set(levels)].sort((a, b) => b - a).flatMap(level => inRows(
    inside.filter((_, i) => levels[i] === level).sort((a, b) => (b.kind === 'hall') - (a.kind === 'hall')),
    isNarrow ? 3 : 4,
  ).map(row => ({ level, row })))

  const annex = isNarrow ? 140 : 180
  const margin = isNarrow ? 26 : 60
  const w = isNarrow ? 520 : 640
  const y = ROOF
  const h = Math.max(rows.length, 1) * (ROW + WALL) + WALL
  const ground = y + Math.max(rows.filter(r => r.level >= 0).length, rows.length ? 0 : 1) * (ROW + WALL) + WALL

  const rooms = rows.flatMap(({ row }, i) => {
    const space = w - WALL * (row.length + 1)
    const total = row.reduce((sum, r) => sum + (WIDTHS[r.kind] ?? 1), 0)
    let x = margin + WALL
    return row.map(r => {
      const width = space * (WIDTHS[r.kind] ?? 1) / total
      const placed = { ...r, x, y: y + WALL + i * (ROW + WALL), w: width, h: ROW }
      x += width + WALL
      return placed
    })
  })
  beside.forEach((r, i) => rooms.push({ ...r, x: margin + w + i * annex, y: ground - 150, w: annex, h: 150 }))
  if (attic) rooms.push({ ...attic, x: margin + w * 0.27, y: y - 50, w: w * 0.46, h: 46 })

  return {
    width: margin * 2 + w + beside.length * annex,
    height: Math.max(y + h, ground) + 14,
    ground,
    house: { x: margin, y, w, h },
    rooms,
  }
}
