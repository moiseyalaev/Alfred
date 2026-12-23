// The colors of lamps in the drawing, mixed with warm light so that they stay muted.

const mix = (color, warm, share) => {
  const parts = (color ?? warm).map((part, i) => Math.round(part * share + warm[i] * (1 - share)))
  return `#${parts.map(part => part.toString(16).padStart(2, '0')).join('')}`
}

/** The light a lamp gives; without a device, or a color, the usual warm one. */
export const lightColor = (device) => mix(device?.color, [255, 217, 138], 0.75)

/** What that light makes of a wall. Yellow turns the dark walls green, so this leans to orange. */
export const wallColor = (device) => mix(device?.color, [232, 150, 62], 0.4)

export const gradientId = (color) => `light-${color.slice(1)}`
