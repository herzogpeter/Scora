// Small local instrument bank. Sources are generated from partials and noise,
// never fetched. Reuse immutable, context-specific tables across every chord.
import type { PlayedNote, Track } from './ensembleTypes'

const tables = new WeakMap<BaseAudioContext, Map<string, PeriodicWave>>()
const noiseBuffers = new WeakMap<BaseAudioContext, AudioBuffer>()

function noise(ctx: BaseAudioContext) {
  let buffer = noiseBuffers.get(ctx)
  if (!buffer) {
    buffer = ctx.createBuffer(1, ctx.sampleRate, ctx.sampleRate)
    const data = buffer.getChannelData(0)
    let seed = 382143
    for (let i = 0; i < data.length; i++) {
      seed = (Math.imul(seed, 1664525) + 1013904223) | 0
      data[i] = seed / 2147483648
    }
    noiseBuffers.set(ctx, buffer)
  }
  return buffer
}

function transient(
  ctx: BaseAudioContext,
  out: AudioNode,
  when: number,
  level: number,
  hz: number,
  decay: number,
  high = false
) {
  const src = ctx.createBufferSource(),
    gain = ctx.createGain(),
    filter = ctx.createBiquadFilter()
  src.buffer = noise(ctx)
  filter.type = high ? 'highpass' : 'bandpass'
  filter.frequency.value = Math.min(ctx.sampleRate * 0.42, hz)
  filter.Q.value = 0.65
  gain.gain.setValueAtTime(0, when)
  gain.gain.linearRampToValueAtTime(level, when + 0.001)
  gain.gain.exponentialRampToValueAtTime(0.000001, when + decay)
  src.connect(filter).connect(gain).connect(out)
  src.start(when)
  src.stop(when + decay)
}

function partial(
  ctx: BaseAudioContext,
  out: AudioNode,
  when: number,
  level: number,
  startHz: number,
  endHz: number,
  length: number
) {
  const tone = ctx.createOscillator(),
    gain = ctx.createGain()
  tone.frequency.setValueAtTime(Math.min(ctx.sampleRate * 0.45, startHz), when)
  tone.frequency.exponentialRampToValueAtTime(
    Math.min(ctx.sampleRate * 0.45, endHz),
    when + Math.min(0.085, length * 0.65)
  )
  gain.gain.setValueAtTime(0, when)
  gain.gain.linearRampToValueAtTime(level, when + 0.002)
  gain.gain.exponentialRampToValueAtTime(0.000001, when + length)
  tone.connect(gain).connect(out)
  tone.start(when)
  tone.stop(when + length)
}

function kit(ctx: BaseAudioContext, out: AudioNode, when: number, note: number, level: number) {
  if (note === 35 || note === 36) {
    partial(ctx, out, when, level * 1.8, 148, 49, 0.59)
    transient(ctx, out, when, level * 0.65, 1450, 0.042)
  } else if ([37, 38, 39, 40].includes(note)) {
    partial(ctx, out, when, level * 0.85, 230, 175, 0.29)
    transient(ctx, out, when, level * 1.8, 2400, note === 37 ? 0.11 : 0.36)
  } else if ([41, 43, 45, 47, 48, 50].includes(note)) {
    const fundamental = 84 * 2 ** ((note - 41) / 9)
    partial(ctx, out, when, level * 1.25, 1.55 * fundamental, fundamental, 0.48)
    transient(ctx, out, when, level * 0.32, 960, 0.058)
  } else {
    const ring = note === 42 || note === 44 ? 0.107 : note === 46 ? 0.49 : 0.95
    transient(ctx, out, when, level * 1.05, 6300, ring, true)
    transient(ctx, out, when, level * 0.52, 9200, 0.078)
    partial(ctx, out, when, level * 0.19, 5260, 5260, ring * 0.75)
  }
}

function waveform(ctx: BaseAudioContext, track: Track, frequency: number, pluck: boolean) {
  let bank = tables.get(ctx)
  if (!bank) {
    bank = new Map()
    tables.set(ctx, bank)
  }
  const p = track.program
  const family = track.family === 'other' && p === 73 ? 'woodwind' : track.family
  // Retain vowel and instrument body resonances across registers.
  const register = Math.round(4 * Math.log2(frequency / 440))
  const key = [family, p, register, pluck].join('-')
  const existing = bank.get(key)
  if (existing) return existing
  const bins = new Float32Array(49)
  const base = 440 * 2 ** (register / 4)
  let energy = 0
  for (let h = 1; h < bins.length; h++) {
    const hz = h * base
    const peak = (center: number, width: number) => Math.exp(-0.5 * ((hz - center) / width) ** 2)
    let w = 1 / h
    if (family === 'voice') {
      // Vowel formants, with a broader choral vowel for program 52.
      const first = p === 52 ? 690 : 820
      w = (0.32 + 1.45 * peak(first, 155) + 1.3 * peak(1180, 185) + 0.79 * peak(2690, 290)) / h ** 0.89
    } else if (p === 6) {
      w = (0.74 + 0.32 * Math.sin(h * 1.87)) / h ** 0.76 // harpsichord
    } else if (family === 'piano') {
      w = p === 4 || p === 5 ? (h === 2 ? 0.32 : 1) / h ** 1.75 : (1 - 0.58 * Math.cos(h * 0.81)) / h ** 1.42
    } else if (family === 'guitar' || p === 46) {
      w = (0.24 + Math.abs(Math.sin(h * (p === 25 ? 0.74 : 1.12)))) / h ** (p >= 27 && p <= 31 ? 0.78 : 1.27)
    } else if (family === 'woodwind') {
      if (p === 71) w = (h % 2 ? 1 : 0.14) / h ** 1.11
      else if (p === 73 || p === 74) w = 1 / h ** 2.35
      else w = (0.69 + 0.95 * peak(p === 68 ? 1540 : 720, 430)) / h ** 0.94
    } else if (family === 'strings' || (family === 'bass' && p === 43)) {
      w =
        (0.76 + 0.52 * peak(460, 170) + 0.72 * peak(2700, 710) + 0.15 * Math.sin(h * 1.61)) /
        h ** (pluck ? 1.48 : 0.86)
    } else if (family === 'brass') {
      w = (0.55 + 0.88 * peak(p === 56 ? 1540 : 820, 530)) / h ** 0.84
    } else if (family === 'bass') {
      w = 1 / h ** (p === 38 ? 2.7 : 1.36)
    } else if (family === 'synth') {
      w = p === 80 ? (h % 2 ? 1 / h : 0) : 1 / h ** (p >= 88 ? 1.31 : 0.91)
    }
    bins[h] = w
    energy += w * w
  }
  // Equalize RMS, leaving space for chords and downstream mixing.
  for (let h = 1; h < bins.length; h++) bins[h] /= Math.sqrt(energy)
  const wave = ctx.createPeriodicWave(new Float32Array(bins.length), bins, { disableNormalization: true })
  if (bank.size >= 96) bank.delete(bank.keys().next().value!)
  bank.set(key, wave)
  return wave
}

export function sound(
  ctx: BaseAudioContext,
  destination: AudioNode,
  note: PlayedNote,
  track: Track,
  when: number,
  duration: number,
  tuning: number
): void {
  if (duration <= 0 || note.velocity <= 0) return
  const velocity = Math.min(1, note.velocity / 127)
  const tech = note.technique.toLowerCase()
  const amount = 0.128 * velocity ** 1.24 * (/accent|marcato|sforz/.test(tech) ? 1.23 : 1)
  const f = tuning * 2 ** ((note.pitch - 69 + note.cents / 100) / 12)
  const { family, program: p } = track
  if (family === 'drums' || track.clef === 'percussion') {
    kit(ctx, destination, when, note.pitch, amount)
    return
  }
  if (p === 47) {
    partial(ctx, destination, when, amount * 1.4, f * 1.1, f, 1.6)
    partial(ctx, destination, when, amount * 0.68, f * 1.51, f * 1.5, 0.79)
    transient(ctx, destination, when, amount * 0.33, 470, 0.115)
    return
  }
  const muted = /mute|palm/.test(tech)
  const short = /stacc|spicc/.test(tech)
  const pluck =
    family === 'guitar' ||
    family === 'piano' ||
    p === 46 ||
    p === 6 ||
    (family === 'bass' && p !== 43) ||
    /pizz|pluck/.test(tech)
  const pad = family === 'synth' && p >= 88
  const sung = family === 'voice'
  const sustain = Math.max(0.015, short ? Math.min(duration * 0.48, 0.22) : duration)
  const rise = pluck
    ? 0.004
    : pad
      ? 0.115
      : sung
        ? 0.062
        : family === 'strings'
          ? 0.039
          : family === 'brass'
            ? 0.028
            : 0.016
  const attack = Math.min(sustain * 0.36, short || /accent/.test(tech) ? rise * 0.5 : rise)
  const release =
    short || muted
      ? 0.032
      : pad
        ? 0.51
        : sung
          ? 0.155
          : family === 'piano' && tech === 'pedal'
            ? 0.52
            : pluck
              ? 0.106
              : 0.085
  const end = when + sustain
  const osc = ctx.createOscillator(),
    amp = ctx.createGain(),
    filter = ctx.createBiquadFilter()
  osc.setPeriodicWave(waveform(ctx, track, f, pluck))
  osc.frequency.value = f
  if (/slide|portamento/.test(tech)) {
    osc.detune.setValueAtTime(-125, when)
    osc.detune.linearRampToValueAtTime(0, when + Math.min(0.12, sustain * 0.5))
  } else if (/bend/.test(tech)) {
    osc.detune.setValueAtTime(0, when + sustain * 0.2)
    osc.detune.linearRampToValueAtTime(100, when + sustain * 0.75)
  }
  const tremble = !pluck && (sung || family === 'strings' || /vibrato/.test(tech))
  if (tremble && sustain > 0.19 && !/straight|non vibrato/.test(tech)) {
    const lfo = ctx.createOscillator(),
      depth = ctx.createGain()
    lfo.frequency.value = (sung ? 5.15 : 5.68) + 0.08 * (note.pitch % 5)
    depth.gain.setValueAtTime(0, when + 0.09)
    depth.gain.linearRampToValueAtTime(sung ? 23 : 10, when + Math.min(0.39, sustain))
    lfo.connect(depth).connect(osc.detune)
    lfo.start(when)
    lfo.stop(end + release)
  }
  // Brass blooms after the onset, while struck strings lose upper partials first.
  filter.type = 'lowpass'
  filter.Q.value = -2
  const top = Math.min(0.44 * ctx.sampleRate, Math.max(f * 2, (muted ? 1170 : 2000) + velocity * 6000))
  filter.frequency.setValueAtTime(family === 'brass' ? top * 0.35 : top, when)
  filter.frequency.linearRampToValueAtTime(top, when + attack)
  filter.frequency.exponentialRampToValueAtTime(
    pluck ? Math.min(top, Math.max(f * 1.7, top * 0.28)) : top * 0.83,
    when + Math.min(sustain, 0.34)
  )

  const strength = amount * (muted ? 0.68 : 1)
  const decay = muted
    ? 0.16
    : p === 6
      ? 0.54
      : family === 'guitar'
        ? 0.97
        : p === 46
          ? 1.2
          : Math.max(0.36, 1.72 * Math.sqrt(220 / f))
  const tail = pluck ? Math.exp(-sustain / decay) : 0.84
  amp.gain.setValueAtTime(0, when)
  amp.gain.linearRampToValueAtTime(strength, when + attack)
  amp.gain.exponentialRampToValueAtTime(Math.max(0.000001, strength * tail), end)
  amp.gain.exponentialRampToValueAtTime(0.000001, end + release)
  osc.connect(filter).connect(amp).connect(destination)
  osc.start(when)
  osc.stop(end + release)
  if (pluck || family === 'woodwind' || family === 'strings') {
    transient(
      ctx,
      destination,
      when,
      strength * (pluck ? 0.22 : 0.105),
      pluck ? 3200 : 1850,
      pluck ? 0.041 : 0.105
    )
  }
  if (family === 'piano' && p !== 6 && f * 2.003 < 0.4 * ctx.sampleRate) {
    partial(ctx, destination, when, strength * 0.28, f * 2.003, f * 2.003, Math.min(sustain + release, 0.65))
  }
}
