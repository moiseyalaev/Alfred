// Turns Home Assistant's rooms into a drawing of a house: which floor each room is on, how wide it
// is and what stands in it. Floors come from Home Assistant when it knows them, else from the names.

// The first match counts, so "Guest bathroom" is a bathroom and "Pool house" is outside
const KINDS = [
  ['garage', /garage|carport/],
  ['driveway', /driveway|parking/],
  ['pool', /\bpool\b|hot tub|jacuzzi/],
  ['patio', /patio|terrace|deck\b|balcony|veranda|bbq|grill/],
  ['porch', /porch|doorstep/],
  ['yard', /outside|outdoor|garden|yard|lawn|exterior|greenhouse/],
  ['toilet', /toilet|\bwc\b|powder|half bath|restroom/],
  ['bath', /bath|shower|ensuite|sauna|spa\b/],
  ['laundry', /laundry|utility|washing/],
  ['server', /server|network|\brack\b|\bit\b|electrical|boiler|furnace|mechanical/],
  ['closet', /closet|wardrobe|dressing|coat/],
  ['pantry', /pantry|larder|wine/],
  ['workshop', /workshop|tools?\b|shed\b|maker|craft|hobby/],
  ['gym', /gym|fitness|exercise|workout|yoga/],
  ['music', /music|piano/],
  ['play', /play|toys?\b|game|arcade/],
  ['nursery', /nursery|baby|crib/],
  ['guest', /guest/],
  ['master', /master|main bed|primary|parents/],
  ['bedroom', /bed|kid|child|\bboys?\b|\bgirls?\b|teen|sleep|\S['’]s? room/],
  ['library', /library|reading/],
  ['study', /office|study|desk|work/],
  ['kitchen', /kitchen/],
  ['dining', /dining|breakfast|\beat/],
  ['stairs', /stair|landing/],
  ['hall', /hall|entr|foyer|corridor|lobby|mud ?room|front door|vestibule/],
  ['living', /living|lounge|family|\btv\b|media|cinema|theat|\bden\b|sitting|front room|great room|sun ?room/],
  ['storage', /storage|store|attic|loft|basement|cellar|unnamed/],
]
const OUTDOORS = new Set(['driveway', 'pool', 'patio', 'porch', 'yard'])
// Rooms high in this list go upstairs, low ones to the ground floor
const DOWNWARDS = [
  'master', 'bedroom', 'nursery', 'guest', 'bath', 'closet', 'library', 'study', 'play', 'music', 'gym', 'storage', 'other',
  'laundry', 'server', 'workshop', 'dining', 'stairs', 'toilet', 'pantry', 'kitchen', 'living', 'hall', 'garage',
]
const UPSTAIRS = new Set(DOWNWARDS.slice(0, DOWNWARDS.indexOf('play')))
const WIDTHS = { living: 1.25, master: 1.2, kitchen: 1.15, garage: 1.2, hall: 0.85, toilet: 0.75, closet: 0.75, pantry: 0.75, server: 0.75 }

const MAX_STORIES = 3
export const WALL = 6

export function kindOf(name) {
  const text = name.toLowerCase()
  if (!text) return 'attic'
  return KINDS.find(([, words]) => words.test(text))?.[0] ?? 'other'
}

const clamp = (value, min, max) => Math.max(min, Math.min(max, value))
const sum = (values) => values.reduce((a, b) => a + b, 0)

function inParts(rooms, count) {
  return Array.from({ length: count }, (_, i) => rooms.slice(
    Math.round(i * rooms.length / count), Math.round((i + 1) * rooms.length / count)))
}

/** The rooms of each story, from the top. Never more than three, so that a room stays big enough to tap. */
function storiesOf(rooms, perStory) {
  const isKnown = rooms.some(r => r.room.floor !== null)
  const levelOf = (r) => isKnown ? r.room.floor ?? 0
    : /basement|cellar/i.test(r.room.name) ? -1
    : UPSTAIRS.has(r.kind) || /attic|loft|upstairs/i.test(r.room.name) ? 1 : 0
  const order = (r) => DOWNWARDS.indexOf(r.kind)
  const levels = [...new Set(rooms.map(levelOf))].sort((a, b) => b - a)
  const stories = levels.map(level => ({
    level, row: rooms.filter(r => levelOf(r) === level).sort((a, b) => order(a) - order(b)),
  }))

  while (stories.length > MAX_STORIES) { // join the two neighbors with the fewest rooms
    const sizes = stories.slice(1).map((s, i) => s.row.length + stories[i].row.length)
    const i = sizes.indexOf(Math.min(...sizes))
    stories.splice(i, 2, { level: Math.max(stories[i].level, stories[i + 1].level), row: [...stories[i].row, ...stories[i + 1].row] })
  }
  while (stories.length < MAX_STORIES) { // split the fullest
    const fullest = stories.reduce((a, b) => b.row.length > a.row.length ? b : a, { row: [] })
    if (fullest.row.length <= perStory) break
    stories.splice(stories.indexOf(fullest), 1, ...inParts(fullest.row, 2).map(row => ({ level: fullest.level, row })))
  }
  // Guessed floors may as well be even ones
  const above = stories.filter(s => s.level >= 0)
  const sizes = above.map(s => s.row.length)
  if (!isKnown && Math.max(...sizes) > perStory && Math.max(...sizes) - Math.min(...sizes) > 1) {
    inParts(above.flatMap(s => s.row), above.length).forEach((row, i) => { above[i].row = row })
  }
  return stories
}

/**
 * Where everything goes, in pixels, for a drawing of this size:
 * { ground, front, roof, house: { x, y, w, h }, rooms: [{ room, kind, variant, x, y, w, h }] }.
 * `ground` is the height of the lawn, `front` how much of it lies in front of the house. `variant` counts the rooms of one kind, so that they can differ.
 * The yard is left of the house, everything else outside right of it, next to the hall.
 * In a narrow drawing the garage is part of the house and the garden lies in front of it.
 */
export default function housePlan(allRooms, { width, height, isNarrow }) {
  const counts = {}
  const all = allRooms.map(room => {
    const kind = kindOf(room.name)
    counts[kind] = (counts[kind] ?? -1) + 1
    return { room, kind, variant: counts[kind] }
  })
  const attic = all.find(r => r.kind === 'attic')
  const garden = all.filter(r => OUTDOORS.has(r.kind) || (!isNarrow && r.kind === 'garage'))
  const inside = all.filter(r => r !== attic && !garden.includes(r))
  const stories = storiesOf(inside, isNarrow ? 4 : 5)
  const count = Math.max(stories.length, 1)

  const front = isNarrow && garden.length ? clamp(height * 0.17, 44, 96) : 0
  const roof = clamp(height * 0.13, attic ? 40 : 26, isNarrow ? 64 : 110)
  const lawn = isNarrow ? 4 : 14
  const sky = isNarrow && height > 380 ? 30 : 0 // for the weather
  const story = clamp((height - sky - roof - front - lawn - WALL) / count, 30, isNarrow ? 150 : 200)
  const h = story * count + WALL
  const y = height - lawn - front - h
  const below = isNarrow ? 0 : stories.filter(s => s.level < 0).length
  const ground = height - lawn - below * story - (below ? WALL : 0)

  const margin = isNarrow ? 10 : 44
  const annex = isNarrow || !garden.length ? 0 : Math.min(130, (width - margin * 2) * 0.45 / garden.length)
  const widest = Math.max(...stories.map(s => s.row.length), 1)
  const w = Math.min(width - margin * 2 - annex * garden.length, widest * story * (isNarrow ? 3 : 1.7))
  const yards = isNarrow ? [] : garden.filter(r => r.kind === 'yard')
  const start = (width - w - annex * garden.length) / 2
  const x = start + annex * yards.length

  const rooms = stories.flatMap(({ row }, i) => {
    const space = w - WALL * (row.length + 1)
    const total = sum(row.map(r => WIDTHS[r.kind] ?? 1))
    let left = x + WALL
    return row.map(r => {
      const placed = { ...r, x: left, y: y + WALL + i * story, w: space * (WIDTHS[r.kind] ?? 1) / total, h: story - WALL }
      left += placed.w + WALL
      return placed
    })
  })
  const beside = (r, left) => ({ ...r, x: left, y: ground - Math.min(story, 150), w: annex, h: Math.min(story, 150) })
  if (isNarrow) {
    garden.forEach((r, i) => rooms.push({ ...r, x: margin + i * (width - margin * 2) / garden.length, y: height - lawn - front + 4, w: (width - margin * 2) / garden.length, h: front - 4 }))
  } else {
    yards.forEach((r, i) => rooms.push(beside(r, start + i * annex)))
    garden.filter(r => r.kind !== 'yard').forEach((r, i) => rooms.push(beside(r, x + w + i * annex)))
  }
  if (attic) rooms.push({ ...attic, x: x + w * 0.28, y: y - roof * 0.72, w: w * 0.44, h: roof * 0.72 })

  return { ground, front, roof, house: { x, y, w, h }, rooms }
}
