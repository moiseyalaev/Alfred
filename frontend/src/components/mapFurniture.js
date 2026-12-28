import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import file from '../assets/furniture.glb?url'

const TINTED = ['main', 'gloss'] // materials that take the color on the map; the others have their own
const SHINY = ['gloss', 'steel', 'dark', 'screen', 'water', 'gold']

let loading = null

/** The models of furniture.glb: { name: { size, parts: [{ geometry, color, isShiny }] } }. A missing color is the map's. */
export function loadFurniture() {
  loading ??= new GLTFLoader().loadAsync(file).then(({ scene }) => {
    scene.updateMatrixWorld()
    const models = {}
    for (const root of scene.children) {
      const parts = []
      root.traverse((mesh) => {
        if (!mesh.isMesh) return
        const { name, color } = mesh.material
        parts.push({ geometry: unpacked(mesh), color: TINTED.includes(name) ? null : color, isShiny: SHINY.includes(name) })
      })
      const around = new THREE.Box3().setFromObject(root, true), size = around.getSize(new THREE.Vector3())
      size.y = around.max.y // from the floor, also for what hangs
      models[root.name] = { size, parts }
    }
    return models
  }).catch((error) => {
    loading = null // so that opening the map again tries again
    throw error
  })
  return loading
}

/** The file has small whole numbers to save space. To move and join the pieces, they need to be meters again. */
function unpacked({ geometry, matrixWorld }) {
  const plain = new THREE.BufferGeometry()
  for (const name of ['position', 'normal', 'color']) {
    const from = geometry.attributes[name], to = new Float32Array(from.count * 3)
    for (let i = 0; i < from.count; i++) to.set([from.getX(i), from.getY(i), from.getZ(i)], i * 3)
    plain.setAttribute(name, new THREE.BufferAttribute(to, 3))
  }
  plain.setIndex(geometry.index)
  return plain.applyMatrix4(matrixWorld)
}

/** A model where the map has it, in its color, as { geometry, isShiny } for each of its parts. */
export function placed({ size, parts }, { x, y, turn, wide, deep, height, bottom, color }) {
  const scale = new THREE.Vector3(wide / size.x, height ? height / size.y : 1, deep / size.z)
  const matrix = new THREE.Matrix4().makeRotationY(-turn * Math.PI / 2).scale(scale)
  // The middle of a model's back is at its origin
  const middle = new THREE.Vector3(0, 0, size.z / 2).applyMatrix4(matrix)
  matrix.setPosition(x - middle.x, bottom, y - middle.z)
  const own = new THREE.Color(color)
  return parts.map((part) => {
    const geometry = part.geometry.clone().applyMatrix4(matrix)
    const { r, g, b } = part.color ?? own, shades = geometry.attributes.color
    for (let i = 0; i < shades.count; i++) shades.setXYZ(i, shades.getX(i) * r, shades.getY(i) * g, shades.getZ(i) * b)
    return { geometry, isShiny: part.isShiny }
  })
}
