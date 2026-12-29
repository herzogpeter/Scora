import { lengthOf, type Measure } from './ensembleTypes'

export function warp(bar: Measure, t: number, inverse = false) {
  const whole = Math.floor(t),
    f = t - whole,
    s = bar.swing
  if (whole + 1 > lengthOf(bar.meter)) return t
  const a = inverse ? s : 0.5,
    b = inverse ? 0.5 : s
  return whole + (f <= a ? (f * b) / a : b + ((f - a) * (1 - b)) / (1 - a))
}
