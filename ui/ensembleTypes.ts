// Positions and durations are quarter-note units. Pitch is always sounding MIDI.
export type Family =
  'voice' | 'strings' | 'woodwind' | 'brass' | 'piano' | 'guitar' | 'bass' | 'drums' | 'synth' | 'other'
export type Track = {
  id: string
  name: string
  family: Family
  program: number
  clef: 'treble' | 'bass' | 'alto' | 'tenor' | 'percussion' | 'tab'
  low: number
  high: number
  transpose: number
  strings: number[]
}
export type EnsembleNote = {
  id: string
  track: string
  voice: number
  pitch: number
  start: number
  duration: number
  cents: number
  velocity: number
  lyric: string
  tie: boolean
  confidence: number | null
  alternatives?: { track: string; support: number }[]
  locked: boolean
  string: number | null
  fret: number | null
  technique: string
  tuplet: number
  offset: number
}
export type Measure = {
  protected?: boolean
  meter: string
  key: string
  bpm: number
  start: number
  end: number
  notes: EnsembleNote[]
  chords: { start: number; symbol: string }[]
  section: string
  swing: number
  pulses?: number[]
}
export type EnsembleScore = {
  version: 2
  accepted: string[]
  id: string
  title: string
  profile: string
  tuning: number
  tracks: Track[]
  bars: Measure[]
  audio: boolean
  captured?: boolean
  assisted?: boolean
  revision: number
}
export const lengthOf = (m: string) => {
  const [num, den] = m.split('/').map(Number)
  return (num * 4) / den
}

export type Profile = { id: string; name: string; description: string; tracks: Track[] }

export type PlayedNote = {
  track: string
  pitch: number
  cents: number
  velocity: number
  technique: string
  start: number
  end: number
}
