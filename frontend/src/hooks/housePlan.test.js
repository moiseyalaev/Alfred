import test from 'node:test'
import assert from 'node:assert/strict'
import housePlan, { kindOf } from './housePlan.js'

const rooms = (...names) => names.map(name => ({ name, floor: null, devices: [] }))
const at = (plan, name) => plan.rooms.find(r => r.room.name === name)
const WIDE = { width: 900, height: 600, isNarrow: false }
const PHONE = { width: 390, height: 520, isNarrow: true }
const HOME = ['Main Guest Room', 'Master Bathroom', 'Master Bedroom', 'Office', 'Front Door', 'Dining Room', "Anna's Room",
  'Front Room', 'Kitchen', 'Laundry', 'Living Room', 'Living Room 2', "Ben's Room", 'Unnamed Room', 'Front Yard', 'Outside', '']

test('recognizes rooms by their names', () => {
  const kinds = {
    'Living Room': 'living', 'Front Room': 'living', 'Master bedroom': 'master', 'Master Bathroom': 'bath',
    'Main Guest Room': 'guest', 'Guest Bathroom': 'bath', "Anna's Room": 'bedroom', 'Anna’s Room': 'bedroom', "James' Room": 'bedroom',
    Garden: 'yard', 'Front Yard': 'yard', 'Front Door': 'hall', 'Server Closet': 'server', 'Game Room': 'play',
    'Dining Room': 'dining', 'Unnamed Room': 'storage', Observatory: 'other', '': 'attic',
  }
  for (const [name, kind] of Object.entries(kinds)) assert.equal(kindOf(name), kind, name)
})

test('puts bedrooms upstairs, and the garage beside the house', () => {
  const plan = housePlan(rooms('Bedroom', 'Kitchen', 'Living room', 'Garage'), WIDE)
  assert.ok(at(plan, 'Bedroom').y < at(plan, 'Kitchen').y)
  assert.equal(at(plan, 'Kitchen').y, at(plan, 'Living room').y)
  assert.ok(at(plan, 'Garage').x >= plan.house.x + plan.house.w)
})

test('puts the yard left of the house, and the porch right of it', () => {
  const plan = housePlan(rooms('Kitchen', 'Front Porch', 'Outdoors'), WIDE)
  const yard = at(plan, 'Outdoors')
  assert.ok(yard.x + yard.w <= plan.house.x)
  assert.equal(at(plan, 'Front Porch').x, plan.house.x + plan.house.w)
})

test('on a phone the garage is on the ground floor and the garden in front of the house', () => {
  const plan = housePlan(rooms('Bedroom', 'Kitchen', 'Garage', 'Garden'), PHONE)
  assert.equal(at(plan, 'Garage').y, at(plan, 'Kitchen').y)
  assert.ok(at(plan, 'Garden').y >= plan.house.y + plan.house.h)
})

test("goes by Home Assistant's floors when it has them", () => {
  const [bedroom, kitchen, cellar] = rooms('Bedroom', 'Kitchen', 'Wine')
  const plan = housePlan([{ ...bedroom, floor: 0 }, { ...kitchen, floor: 1 }, { ...cellar, floor: -1 }], WIDE)
  assert.ok(at(plan, 'Kitchen').y < at(plan, 'Bedroom').y)
  assert.ok(at(plan, 'Bedroom').y < plan.ground && at(plan, 'Wine').y >= plan.ground)
})

test('never has more than three stories', () => {
  const tall = rooms('A', 'B', 'C', 'D', 'E').map((room, i) => ({ ...room, floor: i - 1 }))
  for (const home of [rooms(...HOME), tall, rooms(...Array.from({ length: 24 }, (_, i) => `Bedroom ${i}`))]) {
    for (const size of [WIDE, PHONE]) {
      const { house, rooms: placed } = housePlan(home, size)
      const inside = placed.filter(r => r.y >= house.y && r.y < house.y + house.h && r.x >= house.x && r.x < house.x + house.w)
      assert.ok(new Set(inside.map(r => r.y)).size <= 3)
    }
  }
})

test('in a big home every room is wide enough to tap on a phone', () => {
  for (const r of housePlan(rooms(...HOME), PHONE).rooms) assert.ok(r.w >= 48, `${r.room.name}: ${r.w}`)
})

test('every room fits inside, without overlaps', () => {
  const sizes = [WIDE, PHONE, { ...PHONE, height: 230 }, { ...PHONE, width: 320 }, { ...WIDE, height: 300 }]
  for (const names of [HOME, [...HOME, 'Garage', 'Patio', 'Basement', 'Gym']]) {
    for (const size of sizes) {
      const plan = housePlan(rooms(...names), size)
      assert.equal(plan.rooms.length, names.length)
      for (const [i, a] of plan.rooms.entries()) {
        assert.ok(a.x >= 0 && a.y >= 0 && a.x + a.w <= size.width + 0.01 && a.y + a.h <= size.height + 0.01, `${a.room.name} sticks out`)
        for (const b of plan.rooms.slice(i + 1)) {
          assert.ok(a.x + a.w <= b.x + 0.01 || b.x + b.w <= a.x + 0.01 || a.y + a.h <= b.y + 0.01 || b.y + b.h <= a.y + 0.01,
            `${a.room.name} overlaps ${b.room.name}`)
        }
      }
    }
  }
})

test('draws something for one room, or none', () => {
  assert.equal(housePlan(rooms('Studio'), PHONE).rooms.length, 1)
  assert.ok(housePlan([], WIDE).house.h > 0)
})
