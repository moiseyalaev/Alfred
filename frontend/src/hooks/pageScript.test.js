import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isOutdated } from './pageScript.js'

const HOME_ASSISTANT = 'http://homeassistant.local:8123/api/hassio_ingress/abc'

test('a page is outdated once the server has another script', () => {
  assert.equal(isOutdated(`${HOME_ASSISTANT}/assets/index-old.js`, 'index-new.js'), true)
  assert.equal(isOutdated(`${HOME_ASSISTANT}/assets/index-new.js`, 'index-new.js'), false)
})

test('never outdated when it is unclear', () => {
  assert.equal(isOutdated('http://localhost:5173/src/main.jsx', 'index-new.js'), false)
  assert.equal(isOutdated(`${HOME_ASSISTANT}/assets/index-old.js`, undefined), false)
  assert.equal(isOutdated(undefined, 'index-new.js'), false)
})
