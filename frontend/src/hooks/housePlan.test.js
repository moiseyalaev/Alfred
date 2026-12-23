import test from 'node:test'
import assert from 'node:assert/strict'
import housePlan, { kindOf } from './housePlan.js'

const rooms = (...names) => names.map(name => ({ name, floor: null, devices: [] }))
const at = (plan, name) => plan.rooms.find(r => r.room.name === name)

test('recognizes rooms by their names', () => {
  assert.equal(kindOf('Living Room'), 'living')
  assert.equal(kindOf('Master bedroom'), 'bedroom')
  assert.equal(kindOf('Garden'), 'outside')
  assert.equal(kindOf('Observatory'), 'other')
  assert.equal(kindOf(''), 'attic')
})

test('puts bedrooms upstairs, and the garage beside the house', () => {
  const plan = housePlan(rooms('Bedroom', 'Kitchen', 'Living room', 'Garage'))
  assert.ok(at(plan, 'Bedroom').y < at(plan, 'Kitchen').y)
  assert.equal(at(plan, 'Kitchen').y, at(plan, 'Living room').y)
  assert.ok(at(plan, 'Garage').x >= plan.house.x + plan.house.w)
})

test("goes by Home Assistant's floors when it has them", () => {
  const [bedroom, kitchen, cellar] = rooms('Bedroom', 'Kitchen', 'Wine')
  const plan = housePlan([{ ...bedroom, floor: 0 }, { ...kitchen, floor: 1 }, { ...cellar, floor: -1 }])
  assert.ok(at(plan, 'Kitchen').y < at(plan, 'Bedroom').y)
  assert.ok(at(plan, 'Bedroom').y < plan.ground && at(plan, 'Wine').y >= plan.ground)
})

test('every room fits inside, without overlaps, also in a big home', () => {
  const names = ['Hallway', 'Living', 'Kitchen', 'Dining', 'Den', 'Bath', 'Bedroom 1', 'Bedroom 2', 'Bedroom 3',
    'Office', 'Laundry', 'Gym', 'Garage', 'Garden', '']
  for (const isNarrow of [false, true]) {
    const plan = housePlan(rooms(...names), isNarrow)
    assert.equal(plan.rooms.length, names.length)
    for (const [i, a] of plan.rooms.entries()) {
      assert.ok(a.x >= 0 && a.y >= 0 && a.x + a.w <= plan.width && a.y + a.h <= plan.height, a.room.name)
      for (const b of plan.rooms.slice(i + 1)) {
        assert.ok(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y,
          `${a.room.name} overlaps ${b.room.name}`)
      }
    }
  }
})

test('draws something for one room, or none', () => {
  assert.equal(housePlan(rooms('Studio')).rooms.length, 1)
  assert.ok(housePlan([]).height > 0)
})
