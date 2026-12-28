// Which models from furniture.glb stand for a piece of furniture on the map, and where. models/README.md says
// how the models are made. A model is stretched to the size on the map, so the closest one is taken.

const WOOD = '#b98f68', DARK_WOOD = '#86644c'

// For each kind: its models by their width in meters, its usual color, and how wide one piece of a row is
const KINDS = {
  bed: { models: { bed1: 1.1, bed2: 1.7 }, color: '#7f8fb0' },
  sofa: { models: { sofa1: 1, sofa2: 1.7, sofa3: 2.4 }, color: '#7c93a3' },
  chair: { models: { chair: 0.44 }, color: '#b9a88f' },
  table: { models: { table: 1.6 }, color: WOOD },
  desk: { models: { desk: 1.5 }, color: WOOD },
  tv: { models: { tv: 1.6 }, color: DARK_WOOD },
  cabinet: { models: { cabinet: 0.82 }, color: WOOD, row: 0.9 },
  shelf: { models: { shelf: 0.8 }, color: DARK_WOOD, row: 0.9 },
  rack: { models: { rack: 0.92 }, color: '#4a4f58', row: 1 },
  cupboard: { models: { cupboard: 0.84 }, color: WOOD, row: 0.9 },
  display: { models: { display: 0.94 }, color: DARK_WOOD, row: 1 },
  clothes: { models: { clothes: 1 }, color: '#eef0f3', row: 1 },
  mediawall: { models: { mediawall: 2.3 }, color: DARK_WOOD },
  counter: { models: { counter: 0.6 }, color: '#7a6250', row: 0.6 },
  sink: { models: { sink: 0.6 }, color: '#7a6250' },
  stove: { models: { stove: 0.6 }, color: '#8c4a45' },
  fridge: { models: { fridge: 0.7 }, color: '#b9bfc7' },
  washer: { models: { washer: 0.6 }, color: '#eef0f3' },
  toilet: { models: { toilet: 0.4 }, color: '#eef0f3' },
  bath: { models: { bath: 1.7 }, color: '#eef0f3' },
  shower: { models: { shower: 0.9 }, color: '#eef0f3' },
  plant: { models: { plant: 0.5 }, color: '#5f8d56' },
  tree: { models: { tree: 0.9 }, color: '#3f7048' },
  rug: { models: { rug: 2 }, color: '#8a7f92' },
}
const FACING = { top: 0, right: 1, bottom: 2, left: 3 } // quarter turns from a back at the top of the map
const WIDEST_SINK = 0.9

/**
 * The models for one piece: { model, x, y (the middle), turn, wide, deep, height, bottom, color }.
 * `wide` runs along its back. `height` is undefined where the model's own fits.
 */
export function modelsOf(piece) {
  const kind = KINDS[piece.kind]
  if (!kind) return []
  const turn = FACING[piece.back ?? 'top'], isAcross = turn % 2 === 1
  const [length, deep] = isAcross ? [piece.h, piece.w] : [piece.w, piece.h]
  const [cx, cy] = [piece.x + piece.w / 2, piece.y + piece.h / 2]
  const put = (model, from, to) => { // from and to run along the back, starting at the left or top end
    const off = (from + to) / 2 - length / 2
    return {
      model, x: cx + (isAcross ? 0 : off), y: cy + (isAcross ? off : 0), turn, wide: to - from, deep,
      height: piece.height ?? undefined, bottom: piece.bottom ?? 0, color: piece.color ?? kind.color,
    }
  }
  const row = (model, from, to, each) => {
    const count = Math.max(1, Math.round((to - from) / each)), step = (to - from) / count
    return Array.from({ length: count }, (_, i) => put(model, from + i * step, from + (i + 1) * step))
  }
  if (piece.kind === 'sink' && length > WIDEST_SINK) { // with worktop on both sides
    const start = (length - 0.6) / 2
    return [...row('counter', 0, start, 0.6), put('sink', start, start + 0.6), ...row('counter', start + 0.6, length, 0.6)]
  }
  if (piece.kind === 'table' && piece.round) return [put('roundtable', 0, length)]
  if (kind.row) return row(piece.kind, 0, length, kind.row)
  const fits = Object.entries(kind.models).sort(([, a], [, b]) => Math.abs(a - length) - Math.abs(b - length))
  return [put(fits[0][0], 0, length)]
}
