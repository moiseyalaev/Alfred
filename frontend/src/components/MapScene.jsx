import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'
import { modelsOf } from '../hooks/furniture'
import { lightColor } from '../hooks/lightColors'
import { wallBoxes, wallsOf } from '../hooks/mapGeometry'
import { loadFurniture, placed } from './mapFurniture'
import styles from './HomeMap.module.css'

const FLOORS = { tile: '#8fa0ab', wood: '#a98a6c', carpet: '#8c92a3' }
const OUTSIDE = '#5f7366'
const COLORS = { wall: '#d9dee8', door: '#b98f66', box: '#9aa0ab' }
const LAMP_HEIGHT = 1.05
const MOST_LIGHTS = 8 // each one is worked out for every pixel
const MOST_SHADOWS = 5 // phones have room for few
const NO_3D = 'This browser can’t show 3D here. Switch to House to see your home.'

/** A box in one color, for walls and for furniture without a model. */
function box({ x0, x1, y0, y1, z0, z1 }, color, isSoft) {
  const w = x1 - x0, d = y1 - y0, h = z1 - z0
  const r = Math.min(0.045, w / 2.5, d / 2.5, h / 2.5)
  const shape = isSoft && r > 0.012 ? new RoundedBoxGeometry(w, h, d, 2, r) : new THREE.BoxGeometry(w, h, d).toNonIndexed()
  shape.deleteAttribute('uv')
  shape.translate((x0 + x1) / 2, (z0 + z1) / 2, (y0 + y1) / 2)
  const { r: red, g, b } = new THREE.Color(color), n = shape.attributes.position.count
  const colors = new Float32Array(n * 3)
  for (let i = 0; i < n; i++) colors.set([red, g, b], i * 3)
  shape.setAttribute('color', new THREE.BufferAttribute(colors, 3))
  shape.setIndex([...Array(n).keys()]) // the models have one, and only alike shapes can be joined
  return shape
}

function drawn(width, paint) {
  const canvas = Object.assign(document.createElement('canvas'), { width, height: width })
  paint(canvas.getContext('2d'))
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  return texture
}

/** 1.6 m of floor, as shades of white, so that the material gives it its color. */
const floorTexture = (surface) => {
  const texture = drawn(256, (c) => {
    c.fillStyle = '#fff'
    c.fillRect(0, 0, 256, 256)
    if (surface === 'carpet') for (let i = 0; i < 9000; i++) {
      c.fillStyle = `rgba(0,0,0,${Math.random() * 0.09})`
      c.fillRect(Math.random() * 256, Math.random() * 256, 2, 2)
    }
    if (surface === 'wood') [0.03, 0.12, 0.06, 0.15, 0, 0.1, 0.05, 0.13].forEach((dark, row) => {
      c.fillStyle = `rgba(60,35,10,${dark})`
      c.fillRect(0, row * 32, 256, 32)
      c.fillStyle = 'rgba(30,18,8,.4)'
      c.fillRect(0, row * 32, 256, 1.5)
      c.fillRect((row * 97) % 256, row * 32, 1.5, 32)
    })
    if (surface === 'tile') for (const at of [0, 128]) {
      c.fillStyle = 'rgba(20,30,40,.35)'
      c.fillRect(at, 0, 2, 256)
      c.fillRect(0, at, 256, 2)
    }
  })
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping
  texture.anisotropy = 8
  return texture
}

/** The soft shadow where furniture meets the floor. */
const contactTexture = () => drawn(64, (c) => {
  // Only its shadow falls into the picture. Safari has no blur filter
  Object.assign(c, { shadowColor: 'rgba(0,0,0,.6)', shadowBlur: 12, shadowOffsetX: 100 })
  c.fillRect(12 - 100, 12, 40, 40)
})
const CONTACT = 12 / 40 // how far the picture goes beyond the furniture on each side

function flat(x, y, w, h, z) {
  const plane = new THREE.PlaneGeometry(w, h)
  plane.rotateX(-Math.PI / 2)
  plane.translate(x + w / 2, z, y + h / 2)
  return plane
}

/** The rooms, walls and furniture of a floor. Everything that looks alike is one mesh, so that it draws fast. */
function build(map, floor, textures, models) {
  const group = new THREE.Group()
  const add = (shapes, material, hasShadow) => {
    if (!shapes.length) return
    const mesh = new THREE.Mesh(mergeGeometries(shapes), new THREE.MeshStandardMaterial(material))
    shapes.forEach(s => s.dispose())
    mesh.castShadow = hasShadow
    mesh.receiveShadow = true
    group.add(mesh)
  }

  const walls = wallBoxes(map, floor, wallsOf(map, floor))
  const matte = walls.filter(b => b.kind !== 'glass').map(b => box(b, COLORS[b.kind]))
  const shiny = [], contacts = []
  for (const f of map.furniture.filter(f => f.floor === floor)) {
    const bottom = f.bottom ?? 0
    const pieces = modelsOf(f)
    if (!pieces.length) matte.push(box({ x0: f.x, x1: f.x + f.w, y0: f.y, y1: f.y + f.h, z0: bottom, z1: bottom + (f.height ?? 0.5) }, f.color ?? COLORS.box, true))
    else if (models) for (const piece of pieces) for (const { geometry, isShiny } of placed(models[piece.model], piece)) (isShiny ? shiny : matte).push(geometry)
    if (bottom < 0.05 && f.kind !== 'rug') contacts.push(flat(f.x - f.w * CONTACT, f.y - f.h * CONTACT, f.w * (1 + 2 * CONTACT), f.h * (1 + 2 * CONTACT), 0.006))
  }
  add(matte, { vertexColors: true, roughness: 0.85 }, true)
  add(shiny, { vertexColors: true, roughness: 0.35 }, true)
  add(walls.filter(b => b.kind === 'glass').map(b => box(b, '#9fd4ea')), { vertexColors: true, transparent: true, opacity: 0.45, roughness: 0.1, emissive: '#27414e' }, false)
  add(contacts, { map: textures.contact, transparent: true, depthWrite: false, roughness: 1 }, false)
  for (const r of map.rooms.filter(r => r.floor === floor)) {
    const shape = flat(r.x, r.y, r.w, r.h, 0.002), { uv, position } = shape.attributes
    for (let i = 0; i < uv.count; i++) uv.setXY(i, position.getX(i) / 1.6, -position.getZ(i) / 1.6)
    add([shape], { color: r.is_outside ? OUTSIDE : FLOORS[r.surface], map: textures[r.is_outside ? 'wood' : r.surface], roughness: 0.9 }, false)
  }
  return group
}

function createWorld(canvas) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true })
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio))
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = THREE.PCFShadowMap
  renderer.shadowMap.autoUpdate = false // nothing in the home moves, so another view needs no new shadows
  renderer.toneMapping = THREE.NeutralToneMapping
  renderer.toneMappingExposure = 1
  const scene = new THREE.Scene(), lamps = new THREE.Group()
  const sky = new THREE.HemisphereLight('#e9e6ea', '#5a524c'), sun = new THREE.DirectionalLight('#f3eee6')
  sun.castShadow = true
  sun.shadow.mapSize.set(2048, 2048)
  Object.assign(sun.shadow, { bias: -0.0006, normalBias: 0.03, radius: 5 })
  scene.add(sky, sun, sun.target, lamps)
  const textures = { ...Object.fromEntries(['wood', 'tile', 'carpet'].map(k => [k, floorTexture(k)])), contact: contactTexture() }
  const world = {
    renderer, scene, sky, sun, lamps, textures, camera: null,
    draw: () => { if (world.camera) renderer.render(scene, world.camera) },
    empty: (group) => group.traverse((o) => {
      o.geometry?.dispose()
      o.material?.dispose()
      if (o.isLight) o.dispose()
    }),
  }
  return world
}

/** The rooms in 3D. It draws only when something changed, so a map that nobody touches costs nothing. */
export default function MapScene({ size, map, floor, camera, lamps, isNight }) {
  const canvas = useRef(null)
  const world = useRef(null)
  const [models, setModels] = useState(null)
  const [problem, setProblem] = useState(() => 'WebGL2RenderingContext' in window ? null : NO_3D)

  useEffect(() => {
    const element = canvas.current
    const onRefused = () => setProblem(NO_3D)
    element.addEventListener('webglcontextcreationerror', onRefused)
    let isGone = false
    try {
      world.current = createWorld(element)
    } catch {
      return () => element.removeEventListener('webglcontextcreationerror', onRefused)
    }
    const { renderer, scene, textures, empty } = world.current
    const onRestored = () => { // a phone may take the graphics away from a page in the background
      renderer.shadowMap.needsUpdate = true
      world.current?.draw()
    }
    element.addEventListener('webglcontextrestored', onRestored)
    loadFurniture().then(found => !isGone && setModels(found), () => !isGone && setProblem('The furniture didn’t load. Open the map again to try once more.'))
    return () => {
      isGone = true
      element.removeEventListener('webglcontextcreationerror', onRefused)
      element.removeEventListener('webglcontextrestored', onRestored)
      empty(scene)
      Object.values(textures).forEach(t => t.dispose())
      renderer.dispose()
      world.current = null
    }
  }, [])

  useEffect(() => {
    if (!world.current) return
    world.current.renderer.setSize(size.width, size.height, false)
    world.current.draw()
  }, [size])

  useEffect(() => {
    if (!world.current) return undefined
    const { scene, sun, textures, renderer, draw, empty } = world.current
    const group = build(map, floor, textures, models)
    scene.add(group)
    const middle = new THREE.Box3().setFromObject(group).getBoundingSphere(new THREE.Sphere())
    sun.target.position.copy(middle.center)
    sun.position.copy(middle.center).add(new THREE.Vector3(-0.4, 0.92, -0.34).multiplyScalar(middle.radius * 2))
    const reach = middle.radius
    Object.assign(sun.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: 0.1, far: reach * 4 })
    sun.shadow.camera.updateProjectionMatrix()
    renderer.shadowMap.needsUpdate = true
    draw()
    return () => {
      scene.remove(group)
      empty(group)
    }
  }, [map, floor, models])

  useEffect(() => {
    if (!world.current) return
    world.current.sky.intensity = isNight ? 1.5 : 1.9
    world.current.sun.intensity = isNight ? 1.1 : 2
    world.current.draw()
  }, [isNight])

  // As text, because the states come anew every few seconds
  const lit = JSON.stringify(lamps.map(l => [l.x, l.y, lightColor(l.device), l.device.level ?? 100, Boolean(l.isSpread)]))
  useEffect(() => {
    if (!world.current) return
    const { lamps: group, renderer, draw, empty } = world.current
    empty(group)
    group.clear()
    JSON.parse(lit).forEach(([x, y, color, level, isSpread], i) => {
      const at = new THREE.Vector3(x, LAMP_HEIGHT, y)
      if (i < MOST_LIGHTS) {
        const light = new THREE.PointLight(new THREE.Color(color).lerp(new THREE.Color('#ff9d3c'), 0.35), 2 + level / 100 * 5, 7.5, 1.1)
        light.position.copy(at)
        light.castShadow = i < MOST_SHADOWS
        light.shadow.mapSize.set(512, 512)
        Object.assign(light.shadow, { bias: -0.004, normalBias: 0.04 })
        light.shadow.camera.near = 0.15
        group.add(light)
      }
      if (isSpread) return
      const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.09, 16, 12), new THREE.MeshBasicMaterial({ color: '#fff1cc', toneMapped: false }))
      bulb.position.copy(at)
      group.add(bulb)
    })
    renderer.shadowMap.needsUpdate = true
    draw()
  }, [lit])

  useEffect(() => {
    if (!world.current) return
    world.current.camera = camera.camera
    world.current.draw()
  }, [camera, size])

  return (
    <>
      <canvas ref={canvas} className={styles.scene} style={{ width: size.width, height: size.height }} aria-hidden="true" />
      {problem && <p className={styles.no3d} role="status">{problem}</p>}
    </>
  )
}
