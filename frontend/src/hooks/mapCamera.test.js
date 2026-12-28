import assert from 'node:assert/strict'
import test from 'node:test'
import { areaOf, cameraOf, STEEP, viewOf } from './mapCamera.js'

const SCREEN = { width: 800, height: 600 }

test('a point on the screen and on the floor are the same, from every side', () => {
  for (const angle of [0, -0.3, 2, 4]) {
    const camera = cameraOf({ x: 1, y: 2, scale: 50, angle, tilt: STEEP }, SCREEN)
    const [a, b] = camera.floorAt(...camera.project(2.5, 1.5))
    assert.ok(Math.hypot(a - 2.5, b - 1.5) < 1e-6)
    // Zooming and turning keep what is under the fingers
    const next = cameraOf(camera.holding([a, b], [100, 420], { scale: 90, angle: angle + 0.5 }), SCREEN).project(a, b)
    assert.ok(Math.hypot(next[0] - 100, next[1] - 420) < 1e-6)
  }
})

test('a view shows the whole area between the edges, about as large as it can', () => {
  const area = areaOf([{ x: 0, y: 0, w: 12, h: 4 }, { x: 3, y: 4, w: 5, h: 5 }])
  assert.deepEqual(area, { x: 0, y: 0, w: 12, h: 9 })
  for (const angle of [-0.3, 1.4, 3, 4.5]) {
    const camera = cameraOf(viewOf(area, { angle, tilt: STEEP }, SCREEN, { top: 80, right: 20, bottom: 60, left: 40, most: 500 }), SCREEN)
    const points = [[0, 0], [12, 0], [0, 9], [12, 9]].flatMap(([x, y]) => [camera.project(x, y), camera.project(x, y, 1.3)])
    const xs = points.map(p => p[0]), ys = points.map(p => p[1])
    assert.ok(Math.min(...xs) > 38 && Math.max(...xs) < 782 && Math.min(...ys) > 78 && Math.max(...ys) < 542, `${angle}: ${xs} ${ys}`)
    assert.ok(Math.max(...xs) - Math.min(...xs) > 730 || Math.max(...ys) - Math.min(...ys) > 450)
  }
})
