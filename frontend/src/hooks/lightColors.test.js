import test from 'node:test'
import assert from 'node:assert/strict'
import { lightColor, wallColor } from './lightColors.js'

test('a colored lamp keeps its color, a plain one is warm', () => {
  assert.equal(lightColor({ color: null }), lightColor())
  assert.match(lightColor({ color: [0, 0, 255] }), /^#[0-9a-f]{6}$/)
  const blue = (color) => parseInt(color.slice(5), 16)
  assert.ok(blue(lightColor({ color: [0, 0, 255] })) > blue(lightColor()))
  assert.ok(blue(wallColor({ color: [0, 0, 255] })) > blue(wallColor()))
})
