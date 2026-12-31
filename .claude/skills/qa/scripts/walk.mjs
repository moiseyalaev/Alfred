// Uses each feature of Alfred once, on a computer and on a phone. Free: Claude's replies are scripted.
//   node walk.mjs            everything, in about a minute and a half
//   node walk.mjs "phone"    only the steps whose name matches
// A new feature gets a step here. Check it in Home Assistant (stateOf, steer), not only on the screen.
import { answered, box, expect, finish, goTo, isState, menu, open, says, say, stateOf, steer, step, tool, until } from './alfred.mjs'

const lamp = (service, reply) => tool('control_device', { entity_ids: ['light.desk_lamp'], service, reply })
const PORCH = `alias: Porch light at sunset
triggers:
  - trigger: sun
    event: sunset
actions:
  - action: light.turn_on
    target:
      entity_id: light.porch_light
`
const fix = (title, before, after) => ({
  title, description: 'The lamp then goes off in a bright room, too.', tradeoff: 'None.', kind: 'automation',
  existing_id: 'desk_lamp_away', edits: [{ old: before, new: after }],
})
const MAP = {
  north: 0, floors: ['Ground'],
  rooms: [{ name: 'Living room', x: 0, y: 0, w: 5, h: 4 }, { name: 'Hallway', x: 5, y: 0, w: 8, h: 1.5 },
    { name: 'Bedroom', x: 13, y: 0, w: 4, h: 4 }, { name: 'Office', x: 5, y: 1.5, w: 8, h: 2.5 }],
  openings: [{ kind: 'door', along: 'y', at: 5, start: 0.3, end: 1.2 }, { kind: 'window', along: 'x', at: 4, start: 14, end: 16 }],
  furniture: [{ kind: 'desk', x: 13.2, y: 0.2, w: 1.4, h: 0.7 }, { kind: 'plant', x: 6, y: 3, w: 0.5, h: 0.5 }],
  spots: { 'light.hallway_light': { x: 9, y: 0.7 }, 'light.bedside_lamp': { x: 16, y: 1 }, 'light.desk_lamp': { x: 9, y: 3 } },
}

const desktop = await open()
const phone = await open({ phone: true })
const member = await open({ phone: true, member: true })

const room = (page, name) => page.getByRole('button', { name: new RegExp(`^${name}, `) })
const power = (page, name) => page.getByRole('switch', { name, exact: true })
const isShown = (page, text, ms = 10000) => page.getByText(text).filter({ visible: true }).first().waitFor({ timeout: ms })
const confirmCard = (page) => page.getByRole('group', { name: 'Confirm action' }).filter({ visible: true })
async function newChat(page) {
  await goTo(page, 'Chat')
  await menu(page, 'New conversation')
}
/** Press a switch, and watch that it never shows the old state again. */
async function pressAndWatch(page, name, id, wanted) {
  const button = power(page, name)
  await until(async () => await button.getAttribute('aria-checked') !== String(wanted === 'on'), `${name} to start the other way round`)
  await button.click()
  await isState(id, wanted)
  for (let i = 0; i < 25; i++) {
    expect(await button.getAttribute('aria-checked') === String(wanted === 'on'), `${name} jumped back on the screen after ${i * 0.2}s`)
    await page.waitForTimeout(200)
  }
}

// Home

await step('Home shows the rooms and what changes', desktop, async ({ shot }) => {
  await goTo(desktop, 'Home')
  await room(desktop, 'Office').click()
  await shot('before')
  await steer('call', 'light.turn_off', { entity_id: 'light.desk_lamp' })
  await until(async () => await power(desktop, 'Desk Lamp').getAttribute('aria-checked') === 'false', 'the screen to follow a wall switch')
  await isShown(desktop, 'What just happened')
})

await step('Home switches and dims a light', desktop, async () => {
  await goTo(desktop, 'Home')
  await room(desktop, 'Office').click()
  await pressAndWatch(desktop, 'Desk Lamp', 'light.desk_lamp', 'off')
  await power(desktop, 'Desk Lamp').click()
  await desktop.getByLabel('Desk Lamp: brightness').fill('20')
  await until(async () => (await steer('state', 'light.desk_lamp')).attributes.brightness === 51, 'the lamp to be at 20%')
})

await step('Home says when a lamp does not follow', desktop, async () => {
  await goTo(desktop, 'Home')
  await room(desktop, 'Outside').click()
  await power(desktop, 'Shed Lamp').click()
  await isShown(desktop, /still reports off/)
})

await step('Home keeps showing a press while the lamp reports late', desktop, async () => {
  await goTo(desktop, 'Home')
  await room(desktop, 'Outside').click()
  const lampSwitch = power(desktop, 'Shed Lamp')
  await lampSwitch.click()
  const late = new Promise(r => setTimeout(r, 2500)).then(() => steer('set_sensor', 'light.shed_lamp', 'on')) // like a Hue room
  const before = []
  for (let i = 0; i < 30; i++) {
    before.push(await lampSwitch.getAttribute('aria-checked'))
    await desktop.waitForTimeout(150)
  }
  await late
  await steer('set_sensor', 'light.shed_lamp', 'off')
  expect(!before.slice(before.indexOf('true')).includes('false') && before.includes('true'), `the switch jumped: ${before.join(' ')}`)
})

await step('Home unlocks only after a yes', desktop, async ({ shot }) => {
  await goTo(desktop, 'Home')
  await room(desktop, 'Hallway').click()
  const press = () => desktop.getByRole('button', { name: 'Unlock: Front Door' }).click()
  await press()
  await confirmCard(desktop).waitFor()
  await shot('question')
  expect(await stateOf('lock.front_door') === 'locked', 'the door opened before the yes')
  await confirmCard(desktop).getByRole('button', { name: 'Cancel' }).click()
  await confirmCard(desktop).waitFor({ state: 'hidden' })
  expect(await stateOf('lock.front_door') === 'locked', 'the door opened after Cancel')
  await press()
  await confirmCard(desktop).getByRole('button', { name: 'Confirm' }).click()
  await isState('lock.front_door', 'unlocked')
  await desktop.getByRole('button', { name: 'Lock: Front Door' }).waitFor()
})

await step('Home sets the heating and turns on a scene', desktop, async () => {
  await goTo(desktop, 'Home')
  await room(desktop, 'Living Room').click()
  await desktop.getByRole('button', { name: /: warmer$/ }).click()
  await until(async () => (await steer('state', 'climate.living_room_thermostat')).attributes.temperature > 18, 'a warmer target')
  await desktop.getByRole('button', { name: 'Movie Time' }).click()
  await isState('light.living_room_ceiling', 'off')
})

await step('Home answers a question right there', desktop, async () => {
  await goTo(desktop, 'Home')
  await says(lamp('turn_off', 'The desk lamp is off.'))
  await say(desktop, 'turn off the desk lamp')
  await isShown(desktop, 'The desk lamp is off.')
  await isState('light.desk_lamp', 'off')
})

await step('Home map can be added, used and removed', desktop, async ({ shot }) => {
  await goTo(desktop, 'Home')
  await desktop.getByRole('button', { name: 'Map', exact: true }).click()
  await isShown(desktop, /There is no map of your home yet/)
  await desktop.getByLabel('A map to use').fill(JSON.stringify(MAP))
  await desktop.getByRole('button', { name: 'Use this map' }).click()
  await desktop.locator('canvas').waitFor()
  await desktop.waitForTimeout(2500) // it loads its furniture and glides
  await shot('whole')
  await desktop.getByRole('button', { name: 'Office', exact: true }).click()
  await desktop.waitForTimeout(1500)
  await shot('room')
  const { map, version } = (await steer('app', 'GET', '/api/map')).body
  expect(map.rooms.length === 4, 'the map was not saved')
  await steer('app', 'DELETE', `/api/map?version=${version}`)
  await desktop.getByRole('button', { name: 'House', exact: true }).click()
}, { expects: [/GPU stall|GL Driver Message|swiftshader/i] })

// Chat

await step('Chat asks before it unlocks', desktop, async ({ shot }) => {
  await newChat(desktop)
  await says(tool('control_device', { entity_ids: ['lock.front_door'], service: 'unlock' }), 'Shall I unlock it?')
  await say(desktop, 'unlock the front door')
  await confirmCard(desktop).waitFor()
  await shot('question')
  expect(await stateOf('lock.front_door') === 'locked', 'the door opened before the yes')
  await answered(desktop)
  await says('It is unlocked.')
  await confirmCard(desktop).getByRole('button', { name: 'Confirm' }).click()
  await isState('lock.front_door', 'unlocked')
  await answered(desktop)
  await steer('script')
})

await step('Chat stops when asked', desktop, async () => {
  await newChat(desktop)
  await says(['Let me think about that', 'KEEPS_GOING'])
  await say(desktop, 'tell me a long story')
  await isShown(desktop, 'Let me think about that')
  await desktop.waitForTimeout(1000) // a press right after Send counts as a double tap
  await desktop.getByRole('button', { name: 'Stop Alfred' }).click()
  await answered(desktop, 10000)
  await isShown(desktop, /Nothing in your home was changed/)
})

await step('Chat is still there after closing the page', desktop, async () => {
  await newChat(desktop)
  await says(lamp('turn_off', 'The desk lamp is off.'))
  await say(desktop, 'turn off the desk lamp please')
  await isShown(desktop, 'The desk lamp is off.')
  await answered(desktop)
  await desktop.reload()
  await isShown(desktop, 'turn off the desk lamp please')
  await isShown(desktop, 'The desk lamp is off.')
})

await step('Chat builds an automation after Deploy', desktop, async ({ shot }) => {
  await newChat(desktop)
  await says(tool('propose_automation', { name: 'Porch light at sunset', description: 'On at sunset.', yaml: PORCH }), 'Shall I add it?')
  await say(desktop, 'turn on the porch light at sunset')
  await isShown(desktop, 'Ready to deploy')
  await answered(desktop)
  await desktop.getByRole('button', { name: 'Validate YAML' }).click()
  await isShown(desktop, 'Looks good')
  await shot('draft')
  const before = Object.keys(await steer('automations')).length
  await says(tool('create_automation', { automation_id: '$DRAFT' }), 'It is added.')
  await desktop.getByRole('button', { name: 'Deploy automation to Home Assistant' }).click()
  await isShown(desktop, 'It is added.')
  expect(Object.keys(await steer('automations')).length === before + 1, 'Home Assistant has no new automation')
  await answered(desktop)
  expect(!await desktop.getByText('Ready to deploy').isVisible(), 'the saved draft still says “Ready to deploy”')
})

await step('Chat fixes a broken automation, and history brings the old one back', desktop, async ({ shot }) => {
  await newChat(desktop)
  await says(tool('diagnose', { kind: 'automation', id: 'desk_lamp_away' }),
    tool('propose_solutions', { problem: 'It only runs while the desk is dark.', solutions: [
      fix('Allow it in a bright room', '- below: 50', '- below: 5000'), fix('Wait longer', 'for: 00:00:02', 'for: 00:00:05')] }),
    'I recommend the first.')
  await say(desktop, 'my desk lamp stays on when I leave. Why?')
  await isShown(desktop, 'Allow it in a bright room')
  await answered(desktop)
  await desktop.getByRole('button', { name: 'Show what changes' }).first().click()
  await isShown(desktop, /below: 5000/)
  await shot('options')
  await desktop.getByRole('button', { name: /Allow it in a bright room/ }).click()
  await isShown(desktop, /^Editing · /)
  await shot('changes')
  await says(tool('create_automation', { automation_id: '$DRAFT' }), 'It is fixed.')
  await desktop.getByRole('button', { name: 'Update automation in Home Assistant' }).click()
  await isShown(desktop, 'It is fixed.')
  // Does it do what it should now?
  await steer('set_sensor', 'sensor.desk_illuminance', '300')
  await steer('set_sensor', 'binary_sensor.desk_occupancy', 'on')
  await steer('set_sensor', 'binary_sensor.desk_occupancy', 'off')
  await isState('light.desk_lamp', 'off')

  await menu(desktop, 'Version history')
  const panel = desktop.getByRole('dialog', { name: 'Version history' })
  await panel.getByRole('button', { name: /Desk lamp off when away/ }).click()
  await panel.getByRole('button', { name: /First saved copy/ }).click()
  await shot('versions')
  await panel.getByRole('button', { name: 'Restore this version' }).click()
  await desktop.getByRole('button', { name: 'Restore', exact: true }).click()
  await until(async () => (await steer('automations')).desk_lamp_away.conditions[0].below === 50, 'the old version in Home Assistant')
  await panel.getByRole('button', { name: 'Close history' }).click()
})

await step('Chat saves a scene', desktop, async () => {
  await newChat(desktop)
  await says(tool('propose_scene', { name: 'Reading', description: 'For reading.', yaml: 'name: Reading\nentities:\n  light.reading_lamp:\n    state: "on"\n    brightness: 120\n' }), 'Shall I save it?')
  await say(desktop, 'make a scene for reading')
  await isShown(desktop, 'Deploy scene to Home Assistant')
  await answered(desktop)
  const before = Object.keys(await steer('scenes')).length
  await says(tool('create_scene', { automation_id: '$DRAFT' }), 'It is saved.')
  await desktop.getByRole('button', { name: 'Deploy scene to Home Assistant' }).click()
  await isShown(desktop, 'It is saved.')
  expect(Object.keys(await steer('scenes')).length === before + 1, 'Home Assistant has no new scene')
})

await step('Slash opens an automation to edit', desktop, async ({ shot }) => {
  await newChat(desktop)
  await box(desktop).fill('/coffee')
  await isShown(desktop, 'Morning coffee')
  await shot('list')
  await box(desktop).press('Enter')
  await says('What should change?')
  await desktop.getByRole('button', { name: 'Start editing' }).click()
  await isShown(desktop, 'Editing · Morning coffee')
  await isShown(desktop, 'What should change?')
  await desktop.getByTitle('Dismiss panel').click()
})

// Workshop

await step('Workshop finds the broken automation', desktop, async () => {
  await goTo(desktop, 'Workshop')
  await desktop.getByRole('button', { name: /Hallway light on motion/ }).click()
  await isShown(desktop, 'Problem here')
  await desktop.getByRole('button', { name: 'Turn off', exact: true }).click()
  await isState('automation.hallway_light_on_motion', 'off')
  await says('It waits for a sensor that is gone.')
  await desktop.getByRole('button', { name: 'Find a fix' }).click()
  await isShown(desktop, 'It waits for a sensor that is gone.')
})

await step('Workshop reconnects a hub', desktop, async ({ shot }) => {
  await steer('connect_hub')
  await steer('break_hub', 'stuck')
  await steer('call', 'virtual_hub.set_mode', { mode: 'ok' }) // but only a reload makes Home Assistant notice
  await goTo(desktop, 'Workshop')
  await desktop.getByRole('button', { name: 'Connections', exact: true }).click()
  await desktop.getByRole('button', { name: /Greenhouse Hub/ }).click()
  await desktop.getByRole('button', { name: 'Reconnect' }).click()
  await shot('question')
  await confirmCard(desktop).getByRole('button', { name: 'Confirm' }).click()
  await until(async () => (await steer('hubs'))[0].state === 'loaded', 'the hub to be connected')
  await desktop.getByRole('button', { name: /Greenhouse Hub Connected/ }).waitFor() // and the list follows
}, { expects: [/virtual_hub|closed the connection/] })

await step('Workshop connects a new hub and keeps its password out of the logs', desktop, async ({ shot }) => {
  await goTo(desktop, 'Workshop')
  await desktop.getByRole('button', { name: 'Connections', exact: true }).click()
  const reading = await desktop.getByRole('heading', { level: 2 }).textContent()
  await steer('call', 'virtual_hub.discover', { host: '192.168.1.51' })
  await desktop.getByRole('button', { name: /Greenhouse Hub New/ }).waitFor({ timeout: 25000 }) // found while the list is open
  expect(await desktop.getByRole('heading', { level: 2 }).textContent() === reading, 'the list opened something else by itself')
  await desktop.getByRole('button', { name: /Greenhouse Hub New/ }).click()
  await desktop.getByRole('button', { name: 'Start', exact: true }).click()
  await desktop.locator('input[type=password]').fill('hunter2-virtual')
  await desktop.getByRole('button', { name: 'Continue' }).click()
  await until(async () => (await steer('hubs'))[0]?.state === 'loaded', 'the hub to be connected')
  await desktop.getByRole('button', { name: /Greenhouse Hub New/ }).waitFor({ state: 'hidden' })
  await desktop.getByRole('heading', { name: /Greenhouse Hub/ }).waitFor() // and it stays open
  await isShown(desktop, 'Connected')
  await shot('connected')
  expect(!(await steer('log', {}, true)).some(l => l.startsWith('app:') && l.includes('hunter2')), "the password is in Alfred's log")
}, { expects: [/virtual_hub/] })

await step('Workshop looks for ideas and forgets them', desktop, async ({ shot }) => {
  await goTo(desktop, 'Workshop')
  await desktop.getByRole('button', { name: 'Ideas', exact: true }).click()
  const start = desktop.getByRole('button', { name: 'Start looking' }) // off after an earlier "Forget everything"
  const look = desktop.getByRole('button', { name: 'Look now' })
  await start.or(look).waitFor()
  if (await start.isVisible()) await start.click()
  await look.click({ timeout: 20000 })
  await isShown(desktop, /Last looked/, 20000)
  await shot('looked')
  await desktop.getByRole('button', { name: 'Forget everything' }).click()
  await desktop.getByRole('button', { name: 'Delete ideas and history?' }).click()
  await until(async () => (await steer('app', 'GET', '/api/ideas')).body.changes === 0, 'the history to be gone')
})

// Spending, people

await step('Spending has a limit and an alert', desktop, async ({ shot }) => {
  await menu(desktop, 'API spending')
  const panel = desktop.getByRole('dialog', { name: 'API spending' })
  await panel.getByLabel('Most that one message may cost').selectOption({ label: '$0.50' })
  await until(async () => (await steer('app', 'GET', '/api/usage')).body.message_limit === 50, 'the limit to be saved')
  await panel.getByLabel('Alert me each time this much is spent').selectOption('5')
  await steer('call', 'notify.mobile_app_new_phone', { message: 'before the test' })
  await panel.getByRole('button', { name: 'Send a test' }).click()
  await isShown(desktop, /^Test sent to/)
  expect(await stateOf('virtual_hub.new_phone') !== 'before the test', 'the phone got no notification')
  await shot('panel')
  await desktop.keyboard.press('Escape')
})

await step('Profile is saved', desktop, async ({ shot }) => {
  await menu(desktop, 'Your profile')
  await desktop.getByLabel('What Alfred should know about you').fill('My room is the office.')
  await desktop.getByRole('button', { name: 'Save', exact: true }).click()
  await isShown(desktop, 'Saved.')
  await isShown(desktop, 'Admin-only devices')
  await shot('panel')
  await desktop.keyboard.press('Escape')
})

await step('A member on a phone has no admin controls', member, async ({ shot }) => {
  expect(await member.getByRole('button', { name: 'Workshop' }).count() === 0, 'a member sees the workshop')
  await room(member, 'Hallway').click()
  await isShown(member, 'Admins only')
  await shot('lock')
  await member.getByRole('button', { name: 'Close' }).click()
  await room(member, 'Office').click()
  await pressAndWatch(member, 'Desk Lamp', 'light.desk_lamp', 'off')
})

// Phone

await step('Phone switches a light and turns all lights off', phone, async ({ shot }) => {
  await goTo(phone, 'Home')
  await room(phone, 'Office').click()
  await pressAndWatch(phone, 'Desk Lamp', 'light.desk_lamp', 'off')
  await shot('room')
  await phone.getByRole('button', { name: 'Close' }).click()
  await phone.getByRole('button', { name: /^\d+ on$/ }).click()
  await phone.getByRole('button', { name: 'Lights off', exact: true }).click()
  await isState('light.reading_lamp', 'off')
})

for (const name of ['Locked', '19°', 'For now', 'Recent']) {
  await step(`Phone shortcut ${name}`, phone, async () => {
    await goTo(phone, 'Home')
    await phone.getByRole('group', { name: 'Shortcuts' }).getByRole('button', { name }).click()
    await phone.getByRole('button', { name: 'Close' }).waitFor()
  })
}

await step('Phone shows a draft in its own tab', phone, async ({ shot }) => {
  await newChat(phone)
  await says(tool('propose_automation', { name: 'Porch light at sunset', description: 'On at sunset.', yaml: PORCH }), 'Shall I add it?')
  await say(phone, 'turn on the porch light at sunset')
  await phone.getByRole('tab', { name: 'Draft YAML', selected: true }).waitFor()
  await shot('draft')
  await phone.getByRole('tab', { name: 'Chat' }).click()
  await isShown(phone, 'Shall I add it?')
})

await step('Phone workshop opens an automation', phone, async ({ shot }) => {
  await goTo(phone, 'Workshop')
  await shot('list')
  await phone.getByRole('button', { name: /Hallway light on motion/ }).click()
  await isShown(phone, 'Problem here')
})

// Trouble

await step('Comes back after its backend is killed for memory in the middle of a reply', desktop, async ({ shot }) => {
  await newChat(desktop)
  await says(['Let me look at that', 'KEEPS_GOING'])
  await say(desktop, 'why is the hallway dark?')
  await isShown(desktop, 'Let me look at that')
  await steer('kill', 'backend')
  await answered(desktop, 30000)
  await isShown(desktop, 'The rest of this reply is gone')
  await shot('chat')
  await until(() => steer('app', 'GET', '/api/home').then(r => r.status === 200, () => false), 'Alfred to be back', 20000)
  await goTo(desktop, 'Home')
  await room(desktop, 'Office').click()
  await pressAndWatch(desktop, 'Desk Lamp', 'light.desk_lamp', 'off')
  await goTo(desktop, 'Chat')
  await desktop.reload()
  await isShown(desktop, 'why is the hallway dark?')
  await isShown(desktop, 'I was interrupted before the end of this reply')
}, { expects: [/Alfred's backend stopped/, /ERR_CONNECTION_REFUSED|ERR_EMPTY_RESPONSE|ERR_CONNECTION_RESET|ERR_INCOMPLETE/, /404.*\/reply\/|status of 404/] })

await finish()
