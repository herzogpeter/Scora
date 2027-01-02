import { lengthOf, type EnsembleNote, type EnsembleScore, type Measure } from './ensembleTypes'
import { ticks, tieIndex, type Chain } from './ensembleTies'
import { warp } from './ensembleTiming'

export type Cue = { note: EnsembleNote; reasons: string[] }

function at(bar: Measure, q: number) {
  return bar.start + (warp(bar, q) * (bar.end - bar.start)) / lengthOf(bar.meter)
}

export function durationMs(bar: Measure, note: EnsembleNote) {
  return Math.round(1000 * (at(bar, note.start + note.duration) - at(bar, note.start + note.offset)))
}

export function tiedDurationMs(bars: Measure[], chain: Chain) {
  const first = chain[0]
  const last = chain.at(-1)!
  return Math.round(
    1000 *
      (at(bars[last.index], last.note.start + last.note.duration) -
        at(bars[first.index], first.note.start + first.note.offset))
  )
}

// Queue listening tasks, never a quality estimate. Missing evidence stays missing.
export function priorities(score: EnsembleScore, ties = tieIndex(score.bars)) {
  const staff = new Map(score.tracks.map((t) => [t.id, t]))
  // Carry the latest release across bar lines and nested shorter notes.
  const releases = new Map<string, number>()
  let clock = 0
  return score.bars
    .flatMap((bar, index) => {
      const cues: Cue[] = []
      for (const note of [...bar.notes].sort((a, b) => a.start - b.start)) {
        const track = staff.get(note.track)
        if (!track || track.family === 'drums' || track.clef === 'percussion') continue
        const lane = [note.track, note.voice, note.pitch, note.cents].join('/')
        const release = releases.get(lane) ?? -1
        releases.set(lane, Math.max(release, clock + ticks(note.start + note.duration)))
        const group = ties.get(note.id)
        if (note.locked || (group && group[0].note.id !== note.id)) continue
        const reasons: string[] = []
        if (group?.at(-1)?.note.tie) reasons.push('Unmatched tie')
        if (note.confidence != null && note.confidence < 0.65) reasons.push('Low estimate')
        const choices = note.alternatives?.filter((a) => staff.has(a.track)) ?? []
        const here = choices.find((a) => a.track === note.track)?.support ?? 0
        if (choices.some((a) => a.track !== note.track && a.support > 0 && a.support >= here - 0.1))
          reasons.push('Check staff')
        if (note.technique.startsWith('possible ')) reasons.push(note.technique)
        if (release >= clock + ticks(note.start + note.offset)) reasons.push('Repeat or overlap')
        if (!note.tie && durationMs(bar, note) < 100) reasons.push('Short release')
        if (reasons.length) cues.push({ note, reasons })
      }
      clock += ticks(lengthOf(bar.meter))
      cues.sort(
        (a, b) => b.reasons.length - a.reasons.length || (a.note.confidence ?? 1) - (b.note.confidence ?? 1)
      )
      return cues.length ? [{ index, cues }] : []
    })
    .sort((a, b) => b.cues.length - a.cues.length || a.index - b.index)
}
