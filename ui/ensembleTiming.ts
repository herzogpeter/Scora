import { lengthOf, type Measure } from './ensembleTypes'

function swung(t: number, length: number, s: number, inverse: boolean) {
  const whole = Math.floor(t),
    f = t - whole
  if (whole + 1 > length) return t
  const a = inverse ? s : 0.5,
    b = inverse ? 0.5 : s
  return whole + (f <= a ? (f * b) / a : b + ((f - a) * (1 - b)) / (1 - a))
}

// Compose written swing with the measured beat map. Invert in the opposite order.
export function warp(bar: Measure, t: number, inverse = false) {
  const length = lengthOf(bar.meter)
  if (t <= 0 || t >= length) return t
  const q = inverse ? t : swung(t, length, bar.swing, false)
  const pulses = bar.pulses
  let position = q
  if (pulses?.length) {
    const boundaries = [0, ...pulses, 1]
    const beats = boundaries.length - 1
    const u = q / length
    if (inverse) {
      let k = 0
      while (k < beats - 1 && boundaries[k + 1] <= u) k++
      position = (length * (k + (u - boundaries[k]) / (boundaries[k + 1] - boundaries[k]))) / beats
    } else {
      const k = Math.min(beats - 1, Math.floor(u * beats))
      position = length * (boundaries[k] + (u * beats - k) * (boundaries[k + 1] - boundaries[k]))
    }
  }
  return inverse ? swung(position, length, bar.swing, true) : position
}
