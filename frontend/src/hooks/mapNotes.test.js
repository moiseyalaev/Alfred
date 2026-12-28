import assert from 'node:assert/strict'
import test from 'node:test'
import { mapFromText, mapNotes } from './mapNotes.js'

const room = (name, x) => ({ name, floor: 0, x, y: 0, w: 4, h: 4 })
const map = { rooms: [room('Office', 0), room('Bedroom', 4), room('Hall', 8)], spots: {} }
const device = (id, room, state = 'on') => ({ id, name: id.split('.')[1], room, state })
const at = (x) => ({ floor: 0, x, y: 1 })

test('nothing to say about a home where all is well', () => {
  assert.deepEqual(mapNotes({ ...map, spots: { 'light.a': at(1) } }, [device('light.a', 'office'), device('light.b', 'Bedroom', 'unavailable')]), [])
})

test('devices that fail in one place are likely one problem', () => {
  const spots = { 'light.a': at(1), 'light.b': at(2) }
  const [note] = mapNotes({ ...map, spots }, [device('light.a', 'Office', 'unavailable'), device('light.b', 'Office', 'unavailable')])
  assert.equal(note.title, "2 devices aren't responding")
  assert.match(note.why, /one place, the Office/)
})

test('finds a device that is filed under another room, unless Home Assistant has no such room', () => {
  const spots = { 'light.a': at(1), 'light.b': at(9) }
  const [note, ...more] = mapNotes({ ...map, spots }, [device('light.a', 'Bedroom'), device('light.b', 'Bedroom'), device('light.c', 'Office')])
  assert.deepEqual(note.ids, ['light.a'])
  assert.deepEqual(more, [])
})

test('a pasted map finds its devices by name', () => {
  const devices = [{ id: 'light.a', name: 'Desk Lamp' }, { id: 'light.b', name: 'Twin' }, { id: 'light.c', name: 'Twin' }]
  const text = JSON.stringify({ floors: ['G'], rooms: [room('Office', 0)], named: [{ name: 'desk lamp', x: 1, y: 2 }, { name: 'Twin', x: 1, y: 2 }] })
  const { map, unknown } = mapFromText(text, devices)
  assert.deepEqual(map.spots, { 'light.a': { x: 1, y: 2 } })
  assert.deepEqual(unknown, ['Twin'])
  assert.ok(!('named' in map))
  assert.throws(() => mapFromText('{"rooms": [', devices), /complete/)
  assert.throws(() => mapFromText('[1]', devices), /no rooms/)
})
