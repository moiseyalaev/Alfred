import { isSameName, roomAt } from './mapGeometry.js'

const several = (count, one, many) => count === 1 ? one : `${count} ${many}`

/** What the map shows that a list of rooms doesn't, without Claude: only what is certain. */
export function mapNotes(map, devices) {
  const placed = devices.filter(d => map.spots[d.id])
  const roomOf = ({ id }) => { const { floor, x, y } = map.spots[id]; return roomAt(map, floor, x, y)?.name }
  const known = [...new Set(devices.map(d => d.room).filter(Boolean))]
  const notes = []

  const silent = placed.filter(d => d.state === 'unavailable')
  if (silent.length) {
    const where = [...new Set(silent.map(roomOf).filter(Boolean))]
    notes.push({
      id: 'silent', ids: silent.map(d => d.id), isProblem: true,
      title: several(silent.length, `${silent[0].name} isn't responding`, "devices aren't responding"),
      why: silent.length > 1 && where.length === 1
        ? `All of them are in one place, the ${where[0]}. That often means one shared cause, such as a plug that lost power or a hub that is too far away.`
        : silent.map(d => `${d.name} (${roomOf(d) ?? 'outside the rooms'})`).join(', '),
    })
  }
  const elsewhere = placed.filter(d => {
    const room = roomOf(d)
    // Home Assistant may not have a room for every one on the map, such as a hall
    return room && d.room && known.some(name => isSameName(name, room)) && !isSameName(room, d.room)
  })
  if (elsewhere.length) {
    notes.push({
      id: 'elsewhere', ids: elsewhere.map(d => d.id),
      title: several(elsewhere.length, `${elsewhere[0].name} may be in the wrong room`, 'devices may be in the wrong room'),
      why: `${elsewhere.map(d => `${d.name} is in the ${roomOf(d)} here, but in the ${d.room} in Home Assistant`).join('. ')}. Automations for a whole room go by Home Assistant.`,
    })
  }
  return notes
}

/** The map out of what someone pasted, with `named` devices matched to those of the home. Throws what is wrong. */
export function mapFromText(text, devices) {
  let data
  try {
    data = JSON.parse(text)
  } catch {
    throw new Error('That is not a complete map. Copy all of it and try again.')
  }
  if (!data || typeof data !== 'object' || !Array.isArray(data.rooms)) throw new Error('That is not a map: it has no rooms.')
  const { named = [], ...map } = data
  const spots = { ...map.spots }
  const unknown = []
  for (const { name, ...spot } of named) {
    const found = devices.filter(d => isSameName(d.name, name))
    if (found.length === 1) spots[found[0].id] ??= spot
    else unknown.push(name)
  }
  return { map: { openings: [], furniture: [], ...map, spots }, unknown }
}
