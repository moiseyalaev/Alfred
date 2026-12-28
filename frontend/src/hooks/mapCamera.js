import { PerspectiveCamera, Vector3 } from 'three'

const SEES = 30 // degrees from top to bottom
export const STEEP = 0.95 // how far the camera looks down, in radians

/** The part of the floor that `rooms` cover: { x, y, w, h }. */
export function areaOf(rooms) {
  const x = Math.min(...rooms.map(r => r.x)), y = Math.min(...rooms.map(r => r.y))
  return { x, y, w: Math.max(...rooms.map(r => r.x + r.w)) - x, h: Math.max(...rooms.map(r => r.y + r.h)) - y }
}

/**
 * Looks at the home. `view` is { x, y: the spot of the floor in the middle of the screen, scale: pixels for a
 * meter there, angle: how far the camera went around, tilt }. On the map x grows to the right, y down, z up.
 */
export function cameraOf(view, { width, height }) {
  const { angle, tilt } = view
  const camera = new PerspectiveCamera(SEES, width / height, 0.5, 400)
  const away = height / (2 * Math.tan(SEES / 2 * Math.PI / 180) * view.scale)
  camera.position.set(view.x + Math.sin(angle) * Math.cos(tilt) * away, Math.sin(tilt) * away, view.y + Math.cos(angle) * Math.cos(tilt) * away)
  camera.lookAt(new Vector3(view.x, 0, view.y))
  camera.updateMatrixWorld()
  const project = (x, y, z = 0) => {
    const p = new Vector3(x, z, y).project(camera)
    return [(p.x + 1) / 2 * width, (1 - p.y) / 2 * height]
  }
  const floorAt = (x, y) => {
    const way = new Vector3(x / width * 2 - 1, 1 - y / height * 2, 0.5).unproject(camera).sub(camera.position)
    const far = way.y < -1e-4 ? -camera.position.y / way.y : 1e4 // above the horizon there is no floor
    return [camera.position.x + way.x * far, camera.position.z + way.z * far]
  }
  return {
    camera, scale: view.scale, project, floorAt,
    /** The view with this point of the floor under this point of the screen. */
    holding: ([fx, fy], point, changes = {}) => {
      const next = { ...view, ...changes }
      const [a, b] = cameraOf(next, { width, height }).floorAt(...point)
      return { ...next, x: next.x + fx - a, y: next.y + fy - b }
    },
  }
}

/** The view that shows an area as large as fits between the edges, and not larger than `most` pixels for a meter. */
export function viewOf({ x, y, w, h }, { angle, tilt }, size, { top, right, bottom, left, most }) {
  const corners = [[x, y], [x + w, y], [x, y + h], [x + w, y + h]]
  let view = { x: x + w / 2, y: y + h / 2, scale: Math.min(most, 40), angle, tilt }
  // What is near looks larger, so come closer to it in steps
  for (let i = 0; i < 6; i++) {
    const seen = cameraOf(view, size)
    const points = corners.flatMap(([a, b]) => [seen.project(a, b), seen.project(a, b, 1.3)])
    const [x0, x1] = [Math.min(...points.map(p => p[0])), Math.max(...points.map(p => p[0]))]
    const [y0, y1] = [Math.min(...points.map(p => p[1])), Math.max(...points.map(p => p[1]))]
    const grow = Math.min((size.width - left - right) / (x1 - x0), (size.height - top - bottom) / (y1 - y0))
    const middle = seen.floorAt((x0 + x1) / 2, (y0 + y1) / 2)
    const scale = Math.min(most, Math.max(6, view.scale * grow))
    view = seen.holding(middle, [(left + size.width - right) / 2, (top + size.height - bottom) / 2], { scale })
  }
  return view
}
