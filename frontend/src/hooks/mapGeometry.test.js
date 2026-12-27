import assert from 'node:assert/strict'
import test from 'node:test'
import { inFeet, pushWall, roomAt, toMeters, wallBoxes, wallsOf, wallTops, withoutOverlaps } from './mapGeometry.js'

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
  const boxes = wallBoxes(home, 0, wallsOf(home, 0))
  const inner = boxes.filter(b => b.x0 < 4 && b.x1 > 4 && b.y1 - b.y0 > 0.2 && b.y1 < 3.2)
  assert.ok(inner.every(b => b.y1 <= 1 || b.y0 >= 2))
  assert.equal(boxes.filter(b => b.kind === 'glass').length, 1)
})

test('walls in front of the rooms are low, and those behind them high, from every side', () => {
  const walls = wallsOf(home, 0)
  const topOf = (angle, tilt, find, chosen) => wallTops(home, 0, walls, { angle, tilt }, chosen)[walls.findIndex(find)]
  const back = w => w.along === 'x' && w.at === 0, inner = w => w.along === 'y' && w.at === 4 && !w.out
  assert.ok(topOf(0, 0.9, back) > 1.7)
  assert.ok(topOf(Math.PI, 0.9, back) < 0.4)
  assert.ok(topOf(Math.PI, 1.5, back) > 1, 'from above it hides nothing')
  // The viewer is on the right, so the wall between the rooms hides the kitchen
  assert.ok(topOf(Math.PI / 2, 0.9, inner, ['Kitchen']) < 0.4)
  assert.ok(topOf(Math.PI / 2, 0.9, inner, ['Bedroom']) > 1)
  assert.ok(topOf(Math.PI / 2, 0.9, inner) > 1)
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
