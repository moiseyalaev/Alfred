import assert from 'node:assert/strict'
import test from 'node:test'
import { appendSpoken, joinResults } from './transcript.js'

const result = (transcript, isFinal = false, confidence = 0.9) =>
  Object.assign([{ transcript, confidence }], { isFinal })

test('desktop: joins finished and interim speech', () => {
  assert.equal(joinResults([result('turn on')]), 'turn on')
  assert.equal(joinResults([result('turn on the'), result(' light')]), 'turn on the light')
  assert.equal(
    joinResults([result('turn on the light', true), result(' and close'), result(' the blinds')]),
    'turn on the light and close the blinds',
  )
  assert.equal(joinResults([result('turn it on', true), result('please')]), 'turn it on please')
})

test('desktop: keeps something said twice on purpose', () => {
  assert.equal(joinResults([result('no', true), result(' no wait', true)]), 'no no wait')
})

test('Android: revisions marked final do not repeat words', () => {
  const list = [
    result('turn', true, 0),
    result('turn on', true, 0),
    result('turn on the lie', true, 0),
    result('Turn on the light', true, 0.92),
  ]
  for (let n = 1; n <= list.length; n++) {
    assert.equal(joinResults(list.slice(0, n), { cumulative: true }), list[n - 1][0].transcript)
  }
})

test('Android: a duplicated final counts once, whatever its confidence', () => {
  const list = [result('turn on the light', true, 0.9), result('Turn on the light.', true, 0.9)]
  assert.equal(joinResults(list, { cumulative: true }), 'Turn on the light.')
})

test('Android: separate phrases are both kept', () => {
  const list = [result('turn on the light', true, 0.9), result('and close the blinds', true, 0.9)]
  assert.equal(joinResults(list, { cumulative: true }), 'turn on the light and close the blinds')
})

test('Android: an empty last entry does not lose the words before it', () => {
  const list = [result('turn on the light', true, 0.9), result('', true, 0)]
  assert.equal(joinResults(list, { cumulative: true }), 'turn on the light')
})

test('Android: confidence 0 throughout still gives text', () => {
  const list = [result('turn on', true, 0), result('turn on the light', true, 0), result('', true, 0)]
  assert.equal(joinResults(list, { cumulative: true }), 'turn on the light')
})

test('dictation goes after typed text', () => {
  assert.equal(appendSpoken('', 'hello'), 'hello')
  assert.equal(appendSpoken('please', 'turn it off'), 'please turn it off')
  assert.equal(appendSpoken('please ', 'turn it off'), 'please turn it off')
  assert.equal(appendSpoken('please', ''), 'please')
})
