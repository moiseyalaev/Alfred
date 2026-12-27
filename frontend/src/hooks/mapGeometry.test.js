import assert from 'node:assert/strict'
import test from 'node:test'
import { cameraFor, inFeet, inOrder, pushWall, roomAt, toMeters, wallBoxes, wallsOf, withoutOverlaps } from './mapGeometry.js'

const room = (name, x, y, w, h, more) => ({ name, floor: 0, x, y, w, h, is_part: false, is_outside: false, surface: 'wood', ...more })
const home = {
  north: 0, floors: ['Ground'],
  rooms: [room('Kitchen', 0, 0, 4, 3), room('Bedroom', 4, 0, 3, 3), room('Bedroom', 4, 3, 1, 1, { is_part: true }), room('Porch', 0, 3, 4, 1, { is_outside: true })],
  openings: [{ kind: 'door', floor: 0, along: 'y', at: 4, start: 1, end: 2 }, { kind: 'window', floor: 0, along: 'x', at: 0, start: 5, end: 6 }],
  furniture: [{ floor: 0, x: 3.2, y: 0.2, w: 0.7, h: 0.7, bottom: 0, height: 1, color: '#8a6d52' }],
  spots: { 'light.a': { floor: 0, x: 3.9, y: 1 }, 'light.b': { floor: 0, x: 1, y: 1 } },
}

test('there is one wall between two rooms, and none inside a room or around a porch', () => {
  const walls = wallsOf(home, 0)
  assert.deepEqual(walls.filter(w => w.along === 'y' && w.at === 4), [
    { along: 'y', at: 4, from: 0, to: 3, out: 0 }, { along: 'y', at: 4, from: 3, to: 4, out: -1 },
  ])
  assert.ok(!walls.some(w => w.along === 'x' && w.at === 3 && w.from >= 4 && w.to <= 5), 'the bedroom is open to its other part')
  assert.ok(!walls.some(w => w.at === 4 && w.along === 'x' && w.from < 4), 'the porch has no walls')
})

test('a door is a gap in the wall, a window is glass', () => {
  const boxes = wallBoxes(home, 0, wallsOf(home, 0), [0, 1])
  const inner = boxes.filter(b => b.x0 < 4 && b.x1 > 4 && b.y1 - b.y0 > 0.2 && b.y1 < 3.2)
  assert.ok(inner.every(b => b.y1 <= 1 || b.y0 >= 2))
  assert.equal(boxes.filter(b => b.kind === 'glass').length, 1)
})

test('what stands behind is drawn first, from every side', () => {
  const near = { x0: 0, x1: 1, y0: 2, y1: 3, z0: 0, z1: 1 }, far = { x0: 0, x1: 1, y0: 0, y1: 1, z0: 0, z1: 1 }
  const seen = turn => inOrder([near, far], cameraFor(home, 0, turn, { width: 60, height: 300 }))
  assert.deepEqual(seen(0), [far, near])
  assert.deepEqual(seen(Math.PI), [near, far])
})

test('a point on the screen and on the floor are the same', () => {
  const camera = cameraFor(home, 0, -0.4, { width: 800, height: 600 })
  const [x0, y0] = camera.project(0, 0), [x, y] = camera.project(2.5, 1.5)
  const [a, b] = camera.unproject(x - x0, y - y0)
  assert.ok(Math.abs(a - 2.5) < 1e-9 && Math.abs(b - 1.5) < 1e-9)
})

test('pushing a wall changes both rooms and takes along what stands at it', () => {
  const next = pushWall(home, 0, { along: 'y', at: 4, from: 0, to: 3 }, -1)
  assert.deepEqual(next.rooms.map(r => [r.x, r.w]), [[0, 3], [3, 4], [4, 1], [0, 4]])
  assert.equal(next.openings[0].at, 3)
  assert.equal(next.furniture[0].x, 2.2)
  assert.equal(roomAt(next, 0, next.spots['light.a'].x, 1).name, 'Kitchen')
  assert.deepEqual(next.spots['light.b'], home.spots['light.b'])
  assert.equal(home.rooms[0].w, 4, 'the old one stays, for Undo')
})

test('a room never becomes smaller than a meter, and a small closet stays as it is', () => {
  const wall = { along: 'y', at: 4, from: 0, to: 3 }
  assert.equal(pushWall(home, 0, wall, -50).rooms[0].w, 1)
  const closet = { ...home, rooms: [room('Closet', 0, 0, 0.6, 3), room('Hall', 0.6, 0, 3, 3)] }
  assert.equal(pushWall(closet, 0, { along: 'y', at: 0.6, from: 0, to: 3 }, -0.3), closet)
})

test('sizes can be typed the way people measure', () => {
  assert.equal(inFeet(5.2), '17′ 1″')
  assert.ok(Math.abs(toMeters('17\' 1"') - 5.207) < 0.001)
  assert.ok(Math.abs(toMeters('17.5') - 5.334) < 0.001)
  assert.equal(toMeters('5.2 m'), 5.2)
  assert.equal(toMeters('wide'), null)
})

test('leaves out a name that would lie over an earlier one', () => {
  const at = (text, x, y) => ({ text, x, y })
  const kept = withoutOverlaps([at('Living room', 100, 100), at('Closet', 130, 105), at('Bath', 130, 130)], 6)
  assert.deepEqual(kept.map(l => l.text), ['Living room', 'Bath'])
})
