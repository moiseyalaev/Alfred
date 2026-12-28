import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'
import { modelsOf } from '../hooks/furniture'
import { lightColor } from '../hooks/lightColors'
import { wallBoxes, wallsOf, wallTops } from '../hooks/mapGeometry'
import { loadFurniture, placed } from './mapFurniture'
import styles from './HomeMap.module.css'

const FLOORS = { tile: '#c3c8c9', wood: '#bd9670', carpet: '#b3aca3' }
const OUTSIDE = '#7d8a80'
const COLORS = { wall: '#ece7df', door: '#a87c56', box: '#a4a8b0', frame: '#f6f4f0', slab: '#7b7f87', ground: '#3d474a' }
const WALL_TOP = '#565d6b' // darker, so that the plan of the home stands out
const SLAB = 0.14
const LAMP_HEIGHT = 1.05
const MOST_LIGHTS = 8 // each one is worked out for every pixel
const MOST_SHADOWS = 5 // phones have room for few
const NO_3D = 'This browser can’t show 3D here. Switch to House to see your home.'

/** A box in one color, for walls and for furniture without a model. */
function box({ x0, x1, y0, y1, z0, z1 }, color, { isSoft, top = color } = {}) {
  const w = x1 - x0, d = y1 - y0, h = z1 - z0
  const r = Math.min(0.045, w / 2.5, d / 2.5, h / 2.5)
  const shape = isSoft && r > 0.012 ? new RoundedBoxGeometry(w, h, d, 2, r) : new THREE.BoxGeometry(w, h, d).toNonIndexed()
  shape.deleteAttribute('uv')
  shape.translate((x0 + x1) / 2, (z0 + z1) / 2, (y0 + y1) / 2)
  const sides = new THREE.Color(color).toArray(), above = new THREE.Color(top).toArray(), n = shape.attributes.position.count
  const colors = new Float32Array(n * 3)
  for (let i = 0; i < n; i++) colors.set(shape.attributes.normal.getY(i) > 0.9 ? above : sides, i * 3)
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
  const texture = drawn(512, (c) => {
    c.scale(2, 2)
    c.fillStyle = '#fff'
    c.fillRect(0, 0, 256, 256)
    if (surface === 'carpet') for (let i = 0; i < 40000; i++) {
      c.fillStyle = `rgba(0,0,0,${Math.random() * 0.07})`
      c.fillRect(Math.random() * 256, Math.random() * 256, 1, 1)
    }
    if (surface === 'wood') [0.03, 0.12, 0.06, 0.15, 0, 0.1, 0.05, 0.13].forEach((dark, row) => {
      c.fillStyle = `rgba(60,35,10,${dark})`
      c.fillRect(0, row * 32, 256, 32)
      for (let i = 0; i < 26; i++) { // the grain
        c.fillStyle = `rgba(60,35,10,${Math.random() * 0.07})`
        c.fillRect(Math.random() * 256, row * 32 + Math.random() * 31, 40 + Math.random() * 120, 0.7)
      }
      c.fillStyle = 'rgba(30,18,8,.4)'
      c.fillRect(0, row * 32, 256, 1)
      c.fillRect((row * 97) % 256, row * 32, 1, 32)
    })
    if (surface === 'tile') for (const at of [0, 128]) {
      c.fillStyle = 'rgba(20,30,40,.3)'
      c.fillRect(at, 0, 1.5, 256)
      c.fillRect(0, at, 256, 1.5)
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

/** The same along a wall, across its thickness. */
const cornerTexture = () => drawn(64, (c) => {
  const shade = c.createLinearGradient(0, 0, 0, 64)
  for (const [at, dark] of [[0, 0], [0.3, 0.14], [0.42, 0.42], [0.58, 0.42], [0.7, 0.14], [1, 0]]) shade.addColorStop(at, `rgba(0,0,0,${dark})`)
  c.fillStyle = shade
  c.fillRect(0, 0, 64, 64)
})
const CORNER = 0.34 // meters on each side of the wall

/** Light that fades outwards: a lamp, or with `ground` how the garden ends. */
const glowTexture = (stops) => drawn(128, (c) => {
  const glow = c.createRadialGradient(64, 64, 0, 64, 64, 64)
  stops.forEach(([at, alpha]) => glow.addColorStop(at, `rgba(255,255,255,${alpha})`))
  c.fillStyle = glow
  c.fillRect(0, 0, 128, 128)
})

function flat(x, y, w, h, z) {
  const plane = new THREE.PlaneGeometry(w, h)
  plane.rotateX(-Math.PI / 2)
  plane.translate(x + w / 2, z, y + h / 2)
  return plane
}

/** Adds everything that looks alike as one mesh, so that it draws fast. */
function add(group, shapes, material, { hasShadow = false, isShaded = true } = {}) {
  if (!shapes.length) return
  const mesh = new THREE.Mesh(mergeGeometries(shapes), material.isMaterial ? material : new THREE.MeshStandardMaterial(material))
  shapes.forEach(s => s.dispose())
  mesh.castShadow = hasShadow
  mesh.receiveShadow = isShaded
  group.add(mesh)
}

/** A window's frame, with a bar in the middle of a wide one. */
function frame({ x0, x1, y0, y1, z0, z1, along }) {
  const [from, to] = along === 'x' ? [x0, x1] : [y0, y1], bar = 0.05
  const piece = (a, b, low, high) => box(along === 'x' ? { x0: a, x1: b, y0: y0 - 0.02, y1: y1 + 0.02, z0: low, z1: high } : { x0: x0 - 0.02, x1: x1 + 0.02, y0: a, y1: b, z0: low, z1: high }, COLORS.frame)
  const parts = Math.max(1, Math.round((to - from) / 1.1))
  return [
    piece(from, to, z0, z0 + bar), piece(from, to, z1 - bar, z1),
    ...Array.from({ length: parts + 1 }, (_, i) => from + (to - from - bar) * i / parts).map(at => piece(at, at + bar, z0, z1)),
  ]
}

/** Skirting along the foot of a wall, and posts beside its doors. */
function trim(b, posts) {
  const thin = 0.012, high = Math.min(0.09, b.z1)
  const out = b.along === 'x' ? { y0: b.y0 - thin, y1: b.y1 + thin } : { x0: b.x0 - thin, x1: b.x1 + thin }
  const [low, end] = b.along === 'x' ? ['x0', 'x1'] : ['y0', 'y1']
  return [
    box({ ...b, ...out, z0: 0, z1: high }, COLORS.frame),
    ...posts.filter(p => p.along === b.along && p.at > b[low === 'x0' ? 'y0' : 'x0'] && p.at < b[low === 'x0' ? 'y1' : 'x1']).flatMap(p => [p.start, p.end])
      .flatMap(at => Math.abs(at - b[end]) < 0.01 ? [[at - 0.06, at + 0.01]] : Math.abs(at - b[low]) < 0.01 ? [[at - 0.01, at + 0.06]] : [])
      .map(([from, to]) => box({ ...b, ...out, [low]: from, [end]: to, z1: b.z1 + 0.004 }, COLORS.frame)),
  ]
}

/** The walls as high as `tops` says, which changes as someone turns the map. Their shadows stay the same. */
function buildWalls(map, floor, tops, { wall, glass: pane }) {
  const group = new THREE.Group()
  const walls = wallBoxes(map, floor, wallsOf(map, floor), tops)
  const solid = walls.filter(b => b.kind !== 'glass'), glass = walls.filter(b => b.kind === 'glass')
  const doors = map.openings.filter(o => o.floor === floor && o.kind.endsWith('door'))
  const shapes = isLow => [
    ...solid.filter(b => b.isLow === isLow && b.kind === 'wall' && b.z0 === 0).flatMap(b => trim(b, doors)),
    ...solid.filter(b => b.isLow === isLow).map(b => box(b, COLORS[b.kind], { top: WALL_TOP })),
    ...glass.filter(b => b.isLow === isLow).flatMap(frame),
  ]
  add(group, shapes(false), wall)
  add(group, shapes(true), wall, { isShaded: false }) // they stand in their own shadow
  add(group, glass.map(b => box(b, '#a9d8ea')), pane)
  return group
}

/** The floors and furniture, the ground, and the shadows of the walls. */
function build(map, floor, textures, models) {
  const group = new THREE.Group()
  const walls = wallBoxes(map, floor, wallsOf(map, floor)).filter(b => b.kind !== 'glass')
  add(group, walls.map(b => box(b, COLORS.wall)), { colorWrite: false, depthWrite: false }, { hasShadow: true, isShaded: false })
  const matte = [], shiny = [], contacts = []
  for (const f of map.furniture.filter(f => f.floor === floor)) {
    const bottom = f.bottom ?? 0
    const pieces = modelsOf(f)
    if (!pieces.length) matte.push(box({ x0: f.x, x1: f.x + f.w, y0: f.y, y1: f.y + f.h, z0: bottom, z1: bottom + (f.height ?? 0.5) }, f.color ?? COLORS.box, { isSoft: true }))
    else if (models) for (const piece of pieces) for (const { geometry, isShiny } of placed(models[piece.model], piece)) (isShiny ? shiny : matte).push(geometry)
    if (bottom < 0.05 && f.kind !== 'rug') contacts.push(flat(f.x - f.w * CONTACT, f.y - f.h * CONTACT, f.w * (1 + 2 * CONTACT), f.h * (1 + 2 * CONTACT), 0.006))
  }
  add(group, matte, { vertexColors: true, roughness: 0.8 }, { hasShadow: true })
  add(group, shiny, { vertexColors: true, roughness: 0.28 }, { hasShadow: true })
  add(group, contacts, { map: textures.contact, transparent: true, depthWrite: false, roughness: 1 })
  add(group, walls.filter(b => b.z0 === 0).map((b) => {
    const isX = b.along === 'x'
    const strip = isX ? flat(b.x0, b.y0 - CORNER, b.x1 - b.x0, b.y1 - b.y0 + 2 * CORNER, 0.004) : flat(b.x0 - CORNER, b.y0, b.x1 - b.x0 + 2 * CORNER, b.y1 - b.y0, 0.004)
    const { uv } = strip.attributes
    if (!isX) for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getY(i), uv.getX(i))
    return strip
  }), { map: textures.corner, transparent: true, depthWrite: false, roughness: 1 })
  const rooms = map.rooms.filter(r => r.floor === floor)
  add(group, rooms.map(r => box({ x0: r.x - 0.07, x1: r.x + r.w + 0.07, y0: r.y - 0.07, y1: r.y + r.h + 0.07, z0: -SLAB, z1: -0.002 }, COLORS.slab)), { vertexColors: true, roughness: 1 }, { hasShadow: true })
  for (const r of rooms) {
    const shape = flat(r.x, r.y, r.w, r.h, 0.002), { uv, position } = shape.attributes
    for (let i = 0; i < uv.count; i++) uv.setXY(i, position.getX(i) / 1.6, -position.getZ(i) / 1.6)
    add(group, [shape], { color: r.is_outside ? OUTSIDE : FLOORS[r.surface], map: textures[r.is_outside ? 'wood' : r.surface], roughness: r.surface === 'carpet' ? 1 : 0.55 })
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
  // A plain bright room to mirror, which gives metal, glass and wood their shine
  const studio = new RoomEnvironment(), maker = new THREE.PMREMGenerator(renderer)
  const mirrored = maker.fromScene(studio, 0.04)
  scene.environment = mirrored.texture
  studio.dispose()
  maker.dispose()
  const sky = new THREE.HemisphereLight('#e9e6ea', '#5a524c'), sun = new THREE.DirectionalLight('#f3eee6')
  sun.castShadow = true
  sun.shadow.mapSize.set(2048, 2048)
  Object.assign(sun.shadow, { bias: -0.0006, normalBias: 0.03, radius: 4 })
  scene.add(sky, sun, sun.target, lamps)
  const textures = { ...Object.fromEntries(['wood', 'tile', 'carpet'].map(k => [k, floorTexture(k)])), 
    contact: contactTexture(), corner: cornerTexture(), mirrored,
    lamp: glowTexture([[0, 1], [0.13, 1], [0.2, 0.45], [0.5, 0.12], [1, 0]]), ground: glowTexture([[0, 1], [0.62, 0.9], [1, 0]]),
  }
  // These stay while the walls change, or the browser would prepare them anew with every turn
  const materials = {
    wall: new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.9 }),
    glass: new THREE.MeshStandardMaterial({ vertexColors: true, transparent: true, opacity: 0.35, roughness: 0.08, emissive: '#1d3642' }),
  }
  const world = {
    renderer, scene, sky, sun, lamps, textures, materials, camera: null,
    draw: () => { if (world.camera) renderer.render(scene, world.camera) },
    empty: (group) => group.traverse((o) => {
      o.geometry?.dispose()
      if (!Object.values(materials).includes(o.material)) o.material?.dispose()
      if (o.isLight) o.dispose()
    }),
  }
  return world
}

/** The rooms in 3D. It draws only when something changed, so a map that nobody touches costs nothing. */
export default function MapScene({ size, map, floor, camera, lamps, chosen, view, isNight }) {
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
    const { renderer, scene, textures, materials, empty } = world.current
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
      Object.values({ ...textures, ...materials }).forEach(t => t.dispose())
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
    const wide = middle.radius * 3.2
    add(group, [flat(middle.center.x - wide / 2, middle.center.z - wide / 2, wide, wide, -SLAB)], { color: COLORS.ground, map: textures.ground, transparent: true, depthWrite: false, roughness: 1 })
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

  const tops = wallTops(map, floor, wallsOf(map, floor), view, chosen).join()
  useEffect(() => {
    if (!world.current) return undefined
    const { scene, materials, empty } = world.current
    const group = buildWalls(map, floor, tops.split(',').map(Number), materials)
    scene.add(group)
    return () => {
      scene.remove(group)
      empty(group)
    }
  }, [map, floor, tops])

  useEffect(() => {
    if (!world.current) return
    world.current.sky.intensity = isNight ? 0.6 : 1
    world.current.sun.intensity = isNight ? 0.85 : 2.2
    world.current.scene.environmentIntensity = isNight ? 0.32 : 0.55
    world.current.draw()
  }, [isNight])

  // As text, because the states come anew every few seconds
  const lit = JSON.stringify(lamps.map(l => [l.x, l.y, lightColor(l.device), l.device.level ?? 100, Boolean(l.isSpread)]))
  useEffect(() => {
    if (!world.current) return
    const { lamps: group, renderer, textures, draw, empty } = world.current
    empty(group)
    group.clear()
    JSON.parse(lit).forEach(([x, y, color, level, isSpread], i) => {
      const at = new THREE.Vector3(x, LAMP_HEIGHT, y)
      if (i < MOST_LIGHTS) {
        const light = new THREE.PointLight(new THREE.Color(color).lerp(new THREE.Color('#ff9d3c'), 0.35), 2 + level / 100 * 5, 7.5, 1.1)
        light.position.copy(at)
        light.castShadow = i < MOST_SHADOWS
        light.shadow.mapSize.set(512, 512)
        Object.assign(light.shadow, { bias: -0.004, normalBias: 0.04, radius: 7 })
        light.shadow.camera.near = 0.15
        group.add(light)
      }
      if (isSpread) return
      const bulb = new THREE.Sprite(new THREE.SpriteMaterial({ map: textures.lamp, color: '#ffe3ab', blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false }))
      bulb.scale.setScalar(0.7)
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
  }, [camera, size, map, floor, tops, models])

  return (
    <>
      <canvas ref={canvas} className={styles.scene} style={{ width: size.width, height: size.height }} aria-hidden="true" />
      {problem && <p className={styles.no3d} role="status">{problem}</p>}
    </>
  )
}
