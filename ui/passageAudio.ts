import type { EnsembleScore, PlayedNote, Track } from './ensembleTypes'
import { sample } from './sampleLibrary'
import { sound } from './instrumentSound'
import { clicks, excerpt } from './passageTiming'

export type Performance = { events: PlayedNote[]; tracks: Track[]; tuning: number }
export type Take = {
  name: string
  recording?: AudioBuffer
  plan?: Performance
  pulse?: EnsembleScore
}

function tick(audio: BaseAudioContext, dest: AudioNode, when: number, strong: boolean) {
  const tone = audio.createOscillator()
  tone.frequency.value = strong ? 1480 : 930
  const amp = audio.createGain()
  amp.gain.setValueAtTime(0, when)
  amp.gain.linearRampToValueAtTime(strong ? 0.34 : 0.17, when + 0.001)
  amp.gain.exponentialRampToValueAtTime(0.0001, when + 0.045)
  tone.connect(amp).connect(dest)
  tone.start(when)
  tone.stop(when + 0.05)
}

// Each take uses the same absolute interval, even if bar numbers have changed.
// The silent gap and the final fade are scheduled on the audio clock, so a
// delayed animation frame can't leak a note tail from the first take into B.
export function schedule(audio: BaseAudioContext, takes: Take[], from: number, to: number) {
  const span = to - from
  if (!(span >= 0.001 && span <= 12.000001) || !takes.length || takes.length > 2)
    throw Error('Choose a passage up to twelve seconds long.')
  const prepared = takes.map(({ name, plan, recording, pulse }) => {
    const notes = excerpt(plan?.events ?? [], from, to)
    const beats = pulse ? clicks(pulse, from, to) : []
    if (notes.length > 512 || beats.length > 256)
      throw Error('Choose a shorter or less dense passage for comparison.')
    const tracks = new Map(plan?.tracks.map((t) => [t.id, t]))
    return { name, recording, notes, beats, tracks, tuning: plan?.tuning ?? 440 }
  })
  const start = audio.currentTime + 0.065
  const stride = span + 0.3
  for (const [i, take] of prepared.entries()) {
    const when = start + i * stride
    const gain = audio.createGain()
    const limit = audio.createDynamicsCompressor()
    gain.connect(limit).connect(audio.destination)
    gain.gain.setValueAtTime(0.78, when)
    gain.gain.setValueAtTime(0.78, when + span - Math.min(0.012, span / 8))
    gain.gain.linearRampToValueAtTime(0, when + span)
    if (take.recording) {
      const src = audio.createBufferSource()
      src.buffer = take.recording
      src.connect(gain)
      src.start(when, 0, span)
    }
    for (const n of take.notes) {
      const staff = take.tracks.get(n.track)
      if (!staff) throw Error('The staff list changed. Reopen the comparison.')
      if (!sample(audio, gain, n, staff, when + n.start, n.end - n.start, take.tuning))
        sound(audio, gain, n, staff, when + n.start, n.end - n.start, take.tuning)
    }
    for (const { at, beat } of take.beats) tick(audio, gain, when + (at - from), beat === 0)
  }
  return (now: number) => {
    const elapsed = Math.max(0, now - start)
    const i = Math.floor(elapsed / stride)
    const offset = elapsed - i * stride
    if (i >= takes.length || (i === takes.length - 1 && offset >= span)) return null
    return {
      name: takes[i].name,
      gap: offset >= span,
      at: from + Math.min(span, offset),
      fraction: Math.min(1, offset / span),
    }
  }
}
