import test from 'node:test'
import assert from 'node:assert/strict'
import { homeAssistantApp, isWebView } from './webView.js'

const CHROME = 'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36'
const WEB_VIEW = 'Mozilla/5.0 (Linux; Android 16; SM-S928U; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/143.0.0.0 Mobile Safari/537.36'
const HOME_ASSISTANT = `${WEB_VIEW} Home Assistant/2026.12.1-full (Android 16; SM-S928U)`

const APPLE = (device, system) =>
  `Mozilla/5.0 (${device}) AppleWebKit/605.1.15 (KHTML, like Gecko) Home Assistant/2026.4.0 (io.robbie.HomeAssistant; build:2026.1862; ${system}) Mobile/HomeAssistant, like Safari`
const MAC = APPLE('Macintosh; Intel Mac OS X 10_15_7', 'macOS 15.6.1')
const IPHONE = APPLE('iPhone; CPU iPhone OS 18_7 like Mac OS X', 'iOS 26.1.0')
const IPAD = APPLE('Macintosh; Intel Mac OS X 10_15_7', 'iPadOS 26.1.0')
const SAFARI = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.6 Safari/605.1.15'

test('tells the Home Assistant app and other web views from browsers', () => {
  assert.deepEqual([CHROME, SAFARI, WEB_VIEW, HOME_ASSISTANT, MAC, IPHONE].map(isWebView), [false, false, true, true, true, true])
})

test("tells Home Assistant's apps apart, because their settings differ", () => {
  assert.deepEqual([CHROME, SAFARI, WEB_VIEW].map(homeAssistantApp), [null, null, null])
  assert.deepEqual([HOME_ASSISTANT, MAC, IPHONE, IPAD].map(homeAssistantApp), ['android', 'mac', 'ios', 'ios'])
})
