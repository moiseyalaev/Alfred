import test from 'node:test'
import assert from 'node:assert/strict'
import { isHomeAssistantApp, isWebView } from './webView.js'

const CHROME = 'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36'
const WEB_VIEW = 'Mozilla/5.0 (Linux; Android 16; SM-S928U; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/143.0.0.0 Mobile Safari/537.36'
const HOME_ASSISTANT = `${WEB_VIEW} Home Assistant/2026.12.1-full (Android 16; SM-S928U)`

test('tells the Home Assistant app and other web views from Chrome', () => {
  assert.deepEqual([CHROME, WEB_VIEW, HOME_ASSISTANT].map(isWebView), [false, true, true])
  assert.deepEqual([CHROME, WEB_VIEW, HOME_ASSISTANT].map(isHomeAssistantApp), [false, false, true])
})
