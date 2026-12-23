import test from 'node:test'
import assert from 'node:assert/strict'
import {
  groupScenes, buttonOf, isActive, nameIn, stateText, summarize } from './deviceControls.js'

const device = (kind, state, more = {}) => ({ id: `${kind}.x`, name: 'X', kind, state, level: null, device_class: null, ...more })

test('says how a device is doing', () => {
  assert.equal(stateText(device('light', 'on', { level: 40 })), '40%')
  assert.equal(stateText(device('light', 'on')), 'On')
  assert.equal(stateText(device('cover', 'open', { level: 30 })), '30% open')
  assert.equal(stateText(device('light', 'unavailable')), 'Not responding')
  assert.equal(stateText(device('climate', 'heat', { temperature: 19, target: 20.5 })), '19° now, heating to 20.5°')
  assert.equal(stateText(device('climate', 'off', { temperature: null, target: null })), 'Off')
  assert.equal(stateText(device('climate', 'auto', { temperature: null, target: 21 })), 'Set to 21°')
})

test('a button does the opposite of the state', () => {
  assert.equal(buttonOf(device('lock', 'locked')).service, 'unlock')
  assert.equal(buttonOf(device('lock', 'jammed')).service, 'lock')
  assert.equal(buttonOf(device('cover', 'opening')).service, 'close_cover')
  assert.equal(buttonOf(device('valve', 'closed')).service, 'open_valve')
  assert.equal(buttonOf(device('media_player', 'playing')).service, 'media_pause')
})

test('a device that does not respond is never shown as on', () => {
  assert.equal(isActive(device('light', 'unavailable')), false)
  assert.equal(isActive(device('lock', 'unknown')), false)
})

test("leaves the room out of its devices' names", () => {
  assert.equal(nameIn('Living Room', 'Living Room Ceiling'), 'Ceiling')
  assert.equal(nameIn('Hall', 'Hallway light'), 'Hallway light')
  assert.equal(nameIn('', 'Fan'), 'Fan')
})

test('sums up the home', () => {
  const rooms = (...devices) => [{ name: 'A', temperature: 19.4, devices }, { name: 'B', temperature: null, devices: [] }]
  const calm = summarize(rooms(device('light', 'off'), device('lock', 'locked')))
  assert.deepEqual([calm.lights, calm.doors, calm.warmth], ['Lights off', 'All locked', '19° inside'])
  const busy = summarize(rooms(device('light', 'on'), device('cover', 'open', { device_class: 'garage', name: 'Garage door' })))
  assert.deepEqual([busy.lights, busy.doors], ['1 light on', 'Garage door open'])
  assert.equal(summarize(rooms(device('cover', 'open', { device_class: 'blind' }))).doors, null)
})

test('scenes stand under their room, or under the words they share', () => {
  const rooms = [{ name: 'Office' }, { name: 'Office Nook' }]
  const scenes = ['Bedroom Arctic aurora', 'Bedroom Bright', 'Bedroom Relax', 'Movie Time', 'Movie Night', 'Office Nook Read', 'Relax']
    .map(name => ({ id: name, name, room: name === 'Relax' ? 'Office' : '' }))
  const groups = groupScenes(scenes, rooms).map(g => [g.title, g.room, g.scenes.map(s => s.name)])
  assert.deepEqual(groups, [
    ['', '', ['Movie Time', 'Movie Night']],
    ['Bedroom', '', ['Bedroom Arctic aurora', 'Bedroom Bright', 'Bedroom Relax']],
    ['Office', 'Office', ['Relax']],
    ['Office Nook', 'Office Nook', ['Office Nook Read']],
  ])
  const long = ['Bright', 'Relax', 'Read'].map(name => ({ id: name, name: `Living Room ${name}`, room: '' }))
  assert.equal(groupScenes(long, [])[0].title, 'Living Room')
})
