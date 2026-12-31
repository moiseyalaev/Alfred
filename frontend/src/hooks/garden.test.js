import assert from 'node:assert/strict'
import test from 'node:test'
import { gardenOf, hidesRoom } from './garden.js'

const room = (name, x, y, w, h, more) => ({ name, floor: 0, x, y, w, h, is_part: false, is_outside: false, surface: 'wood', ...more })
const HOME = {
  rooms: [room('Kitchen', 0, 0, 5, 4), room('Bedroom', 5, 0, 6, 4), room('Porch', 0, 4, 3, 2, { is_outside: true }), room('Attic', 0, 0, 5, 4, { floor: 1 })],
  openings: [{ floor: 0, kind: 'outer_door', along: 'x', at: 4, start: 1, end: 2 }, { floor: 0, kind: 'window', along: 'x', at: 0, start: 6, end: 8 }],
}
const gap = (r, { x, y }) => Math.hypot(Math.max(r.x - x, 0, x - r.x - r.w), Math.max(r.y - y, 0, y - r.y - r.h))
const here = HOME.rooms.filter(r => r.floor === 0)

test('nothing in the garden stands in a room, on a path or in another tree', () => {
  const { trees, plants, stones } = gardenOf(HOME, 0)
  assert.ok(trees.length > 4 && plants.length > 2 && stones.length === 5)
  for (const t of trees) {
    assert.ok(here.every(r => gap(r, t) > t.wide / 2 + 2))
    assert.ok(stones.every(s => Math.hypot(s.x - t.x, s.y - t.y) > t.wide / 2))
    assert.ok(trees.every(o => o === t || Math.hypot(o.x - t.x, o.y - t.y) > (o.wide + t.wide) / 2))
  }
  for (const p of [...plants, ...stones]) assert.ok(here.every(r => gap(r, p) > 0.2))
  assert.ok(stones[0].y > 6, 'the path starts after the porch')
})

test('the garden stays the same, also in snow, and other floors have none', () => {
  const spots = ({ trees, plants }) => [...trees, ...plants].map(({ model, x, y }) => [model, x, y])
  assert.deepEqual(gardenOf(HOME, 0), gardenOf(HOME, 0))
  assert.deepEqual(spots(gardenOf(HOME, 0)), spots(gardenOf(HOME, 0, true)))
  assert.deepEqual(gardenOf(HOME, 1), { trees: [], plants: [], stones: [] })
})

test('a tree hides a room only from the other side, and from low down', () => {
  const { trees } = gardenOf(HOME, 0)
  for (let angle = 0; angle < 6.2; angle += 0.4) assert.ok(trees.every(t => !hidesRoom(t, here, { angle, tilt: 0.95 })), 'none from the usual height')
  const tree = { x: 5, y: 7.5, wide: 2, height: 3 }
  assert.ok(hidesRoom(tree, here, { angle: 0, tilt: 0.4 }))
  assert.ok(!hidesRoom(tree, here, { angle: Math.PI, tilt: 0.4 }))
})
