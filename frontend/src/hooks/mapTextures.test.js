import assert from 'node:assert/strict'
import test from 'node:test'
import { contactPixels, cornerPixels, floorPixels, glowPixels } from './mapTextures.js'

const at = ({ data, size }, x, y) => [...data.slice((y * size + x) * 4, (y * size + x) * 4 + 4)]

test('light and the ground are white all over, and fade to nothing at the edge', () => {
  const glow = glowPixels([[0, 1], [0.62, 0.9], [1, 0]])
  assert.deepEqual(at(glow, 64, 64), [255, 255, 255, at(glow, 64, 64)[3]])
  assert.ok(at(glow, 64, 64)[3] >= 253 && at(glow, 0, 64)[3] <= 1 && at(glow, 0, 0)[3] <= 1)
  for (let i = 0; i < glow.data.length; i += 4) assert.ok(glow.data[i] === 255 && glow.data[i + 1] === 255 && glow.data[i + 2] === 255)
})

test('shadows are black, dark in the middle and gone at the edge', () => {
  for (const [shadow, dark] of [[contactPixels(), 140], [cornerPixels(), 100]]) {
    const [r, g, b, a] = at(shadow, 32, 32)
    assert.ok(r + g + b === 0 && a > dark && at(shadow, 32, 0)[3] < 12)
  }
})

test('floors are solid and mostly white, so that the material colors them', () => {
  for (const surface of ['wood', 'carpet', 'tile']) {
    const { data, size } = floorPixels(surface)
    assert.equal(data.length, size * size * 4)
    let sum = 0
    for (let i = 0; i < data.length; i += 4) {
      assert.equal(data[i + 3], 255)
      sum += data[i]
    }
    assert.ok(sum / (size * size) > 200)
  }
})
