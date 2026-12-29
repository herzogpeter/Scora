import type { EnsembleNote, EnsembleScore, Track } from './ensembleTypes'

// Use the orchestral section for the basses, but keep electric bass in the rhythm section.
export function section(t: Track) {
  if (t.family === 'bass' && t.program === 43) return 'strings'
  if (t.family === 'other') return t.name
  return t.family
}

export function extract(score: EnsembleScore, track: Track, scope: string) {
  if (scope === 'all') return score
  const keep = scope === 'staff' ? [track] : score.tracks.filter((t) => section(track) === section(t))
  const ids = new Set(keep.map((t) => t.id))
  const suffix = scope === 'staff' ? track.name : section(track)
  return {
    ...score,
    title: score.title.slice(0, 103) + ' · ' + suffix.slice(0, 54),
    tracks: keep,
    bars: score.bars.map((b) => ({ ...b, notes: b.notes.filter((n) => ids.has(n.track)) })),
  }
}

// A player may share a concert pitch even when another part has a different written pitch.
// Preserve the source and pin the new entry. Avoid silently duplicating a unison twice.
export function double(score: EnsembleScore, index: number, note: EnsembleNote, target: Track) {
  const bar = score.bars[index]
  if (note.pitch < target.low || note.pitch > target.high) throw Error('Pitch outside the destination range.')
  if (
    bar.notes.some(
      (n) =>
        n.track === target.id &&
        n.pitch === note.pitch &&
        n.cents === note.cents &&
        Math.abs(n.start - note.start) < 1e-6
    )
  )
    throw Error('This unison is already present.')
  const added: EnsembleNote = {
    ...note,
    id: crypto.randomUUID(),
    track: target.id,
    confidence: null,
    locked: true,
    lyric: '',
    technique: '',
    string: null,
    fret: null,
    tie: false,
  }
  const bars = score.bars.slice()
  bars[index] = { ...bar, notes: [...bar.notes, added] }
  return { changed: { ...score, bars }, added }
}
