import { lengthOf, type EnsembleScore, type Measure, type PlayedNote } from './ensembleTypes'
import { warp } from './ensembleTiming'

export function pulses(bar: Measure) {
  const count = Number(bar.meter.split('/')[0])
  return Array.from({ length: count }, (_, beat) => ({
    beat,
    at:
      bar.start +
      ((bar.end - bar.start) * warp(bar, (beat * lengthOf(bar.meter)) / count)) / lengthOf(bar.meter),
  }))
}

export function interval(score: EnsembleScore, index: number, count = 2) {
  const from = score.bars[index].start
  const end = score.bars[Math.min(index + count, score.bars.length) - 1].end
  return { from, to: Math.min(from + 12, end) }
}

export function clicks(score: EnsembleScore, from: number, to: number) {
  return score.bars.flatMap((b, i) =>
    b.end <= from || b.start >= to
      ? []
      : pulses(b)
          .filter(({ at }) => at >= from && at < to)
          .map(({ at, beat }) => ({ at, beat, bar: i }))
  )
}

export function excerpt(events: PlayedNote[], from: number, to: number) {
  return events
    .filter((n) => n.end > from && n.start < to)
    .map((n) => ({
      ...n,
      start: Math.max(n.start, from) - from,
      end: Math.min(n.end, to) - from,
    }))
}

export function barAt(score: EnsembleScore, seconds: number) {
  return Math.max(
    0,
    score.bars.findLastIndex((b) => b.start <= seconds + 1e-8)
  )
}

// A pickup is specified in the new written quarters. Give the musician the
// corresponding recording times of the existing pulses, including the next
// old downbeat when reading in half time.
export function openingPulses(score: EnsembleScore, scale: number, meter: string) {
  const options: { pickup: number; seconds: number }[] = []
  const limit = lengthOf(meter)
  if (!Number.isFinite(limit) || limit <= 0) return options
  let pos = 0
  for (const bar of score.bars) {
    const unit = (4 * scale) / Number(bar.meter.split('/')[1])
    for (const { at, beat } of pulses(bar)) {
      const pickup = pos + beat * unit
      if (pickup >= limit || options.length >= 64) return options
      if (Number.isInteger(pickup * 8)) options.push({ pickup, seconds: at })
    }
    pos += scale * lengthOf(bar.meter)
  }
  return options
}
