// Makes what Blender wrote small enough to load on a phone: node pack.mjs from.glb to.glb
// Uses only what three.js reads without a decoder, because the app's CSP allows no WebAssembly.
import { NodeIO } from '@gltf-transform/core'
import { KHRMeshQuantization } from '@gltf-transform/extensions'
import { dedup, prune, quantize, weld } from '@gltf-transform/functions'

const [from, to] = process.argv.slice(2)
const io = new NodeIO().registerExtensions([KHRMeshQuantization])
const file = await io.read(from)
for (const mesh of file.getRoot().listMeshes()) {
  for (const part of mesh.listPrimitives()) {
    const shade = part.getAttribute('COLOR_0')
    // In steps, which pack better, and never black: a corner inside another part would darken all of its side
    const next = new Uint8Array(shade.getCount() * 3)
    for (let i = 0; i < shade.getCount(); i++) next.fill(Math.round((0.28 + 0.72 * shade.getElement(i, [])[0]) * 24) / 24 * 255, i * 3, i * 3 + 3)
    shade.setType('VEC3').setArray(next).setNormalized(true)
  }
}
await file.transform(dedup(), weld(), quantize({ quantizePosition: 11, quantizeNormal: 8, quantizationVolume: 'mesh' }), prune())
await io.write(to, file)
