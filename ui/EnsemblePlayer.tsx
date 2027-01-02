import { useEffect, useRef, useState } from 'react'
import { Play, Square, Repeat, Headphones, Volume2 } from 'lucide-react'
import { json, send } from './model'
import type { EnsembleContext } from './Ensemble'
import { lengthOf, type PlayedNote } from './ensembleTypes'
import { warp } from './ensembleTiming'
import { sound } from './instrumentSound'
import { sample } from './sampleLibrary'
import './ensemblePlayer.css'

type Session = {
  ctrl: AbortController
  audio: AudioContext
  gain: GainNode
  channels: Map<string, GainNode>
  index: number
  timer?: number
  frame?: number
}

function mix(session: Session, volume: number, only: string) {
  const now = session.audio.currentTime
  session.gain.gain.setTargetAtTime(volume, now, 0.012)
  session.channels.forEach((node, id) => node.gain.setTargetAtTime(!only || id === only ? 1 : 0, now, 0.012))
}

export function EnsemblePlayer({ ctx }: { ctx: EnsembleContext }) {
  const { score, index, track } = ctx
  const [volume, level] = useState(0.78)
  const [solo, isolate] = useState(false)
  const [loop, repeat] = useState(false)
  const [playing, play] = useState(false)
  const session = useRef<Session | null>(null)
  const latest = useRef(ctx)
  latest.current = ctx
  useEffect(() => {
    if (session.current) mix(session.current, volume, solo ? track.id : '')
  }, [volume, solo, track.id])
  function stop() {
    const s = session.current
    if (!s) return
    session.current = null
    s.ctrl.abort()
    clearInterval(s.timer)
    if (s.frame !== undefined) cancelAnimationFrame(s.frame)
    s.gain.disconnect()
    void s.audio.close()
    latest.current.playhead?.(null)
    window.dispatchEvent(new CustomEvent('scora-play', { detail: 'stopped' }))
    play(false)
  }
  useEffect(() => {
    function interrupt(e: Event) {
      if (['recording', 'passage'].includes((e as CustomEvent).detail)) stop()
    }
    window.addEventListener('scora-play', interrupt)
    return () => {
      window.removeEventListener('scora-play', interrupt)
      stop()
    }
  }, [score])
  useEffect(() => {
    if (session.current && index !== session.current.index) stop()
  }, [index])
  async function start(repeating: boolean) {
    stop()
    const ctrl = new AbortController()
    const fail = (e: unknown) => {
      if (ctrl.signal.aborted) return
      stop()
      latest.current.warn('Score playback failed. ' + (e as Error).message)
    }
    try {
      const audio = new AudioContext()
      const gain = audio.createGain()
      const s: Session = { ctrl, audio, gain, index, channels: new Map() }
      session.current = s
      play(true)
      window.dispatchEvent(new CustomEvent('scora-play', { detail: 'score' }))
      const limit = audio.createDynamicsCompressor()
      limit.threshold.value = -6
      limit.knee.value = 4
      limit.ratio.value = 20
      limit.attack.value = 0.002
      limit.release.value = 0.12
      gain.connect(limit).connect(audio.destination)
      const tracks = new Map(
        score.tracks.map((t, i) => {
          const node = audio.createGain()
          const pan = audio.createStereoPanner()
          pan.pan.value = ['drums', 'bass', 'voice'].includes(t.family)
            ? 0
            : score.tracks.length > 1
              ? (i / (score.tracks.length - 1) - 0.5) * 0.8
              : 0
          node.connect(pan).connect(gain)
          s.channels.set(t.id, node)
          return [t.id, t]
        })
      )
      mix(s, volume, solo ? track.id : '')
      const [plan] = await Promise.all([
        json<{ events: PlayedNote[]; duration: number }>('ensemble/plan', {
          ...send(score),
          signal: ctrl.signal,
        }),
        audio.resume(),
      ])
      if (ctrl.signal.aborted) return
      const bars = score.bars
      const from = bars[index].start
      const to = repeating ? bars[index].end : plan.duration
      const span = to - from
      if (span < 0.001) throw new Error('No playable time in this bar.')
      // Notes already sounding at the entry point include pedal sustains and ties.
      const events = plan.events.filter((n) => n.end > from && n.start < to).sort((a, b) => a.start - b.start)
      const base = audio.currentTime + 0.045
      let cursor = 0,
        cycle = 0
      function schedule() {
        if (ctrl.signal.aborted) return
        const now = audio.currentTime
        try {
          while (events.length) {
            if (cursor === events.length) {
              if (!repeating) break
              cursor = 0
              cycle = Math.max(cycle + 1, Math.floor((now - base) / span))
            }
            const note = events[cursor]
            const origin = base + cycle * span - from
            const when = origin + Math.max(from, note.start)
            if (when > now + 0.18) break
            cursor++
            const at = Math.max(when, now)
            const duration = origin + Math.min(note.end, to) - at
            if (duration < 0.001) continue
            const part = tracks.get(note.track)!
            const dest = s.channels.get(note.track)!
            if (!sample(audio, dest, note, part, at, duration, score.tuning))
              sound(audio, dest, note, part, at, duration, score.tuning)
          }
          if (!repeating && now > base + span + 0.1) stop()
        } catch (e) {
          fail(e)
        }
      }
      function mark() {
        if (ctrl.signal.aborted) return
        const elapsed = Math.max(0, audio.currentTime - base)
        const t = from + (repeating ? elapsed % span : Math.min(elapsed, span))
        while (s.index < bars.length - 1 && t >= bars[s.index + 1].start) s.index++
        const c = latest.current
        if (c.index !== s.index) c.go(s.index)
        else {
          const bar = bars[s.index]
          const q = (lengthOf(bar.meter) * (t - bar.start)) / (bar.end - bar.start)
          c.playhead?.(t > bar.end ? null : warp(bar, q, true))
        }
        s.frame = requestAnimationFrame(mark)
      }
      s.timer = window.setInterval(schedule, 45)
      s.frame = requestAnimationFrame(mark)
      schedule()
    } catch (e) {
      fail(e)
    }
  }
  return (
    <div className="ens-player">
      <button
        className="outlined"
        aria-label={playing ? 'Stop score' : 'Play score'}
        title={playing ? 'Stop score' : 'Play from this bar and follow the score'}
        onClick={() => (playing ? stop() : void start(loop))}
      >
        {playing ? <Square /> : <Play />} Score
      </button>
      <button
        className="icon"
        aria-label="Loop score bar"
        title="Restart and loop this bar"
        aria-pressed={loop}
        onClick={() => {
          repeat(!loop)
          if (playing) void start(!loop)
        }}
      >
        <Repeat />
      </button>
      <button
        className="icon"
        aria-label="Solo selected staff"
        title={solo ? 'Hear all staves' : 'Solo ' + track.name}
        aria-pressed={solo}
        onClick={() => isolate(!solo)}
      >
        <Headphones />
      </button>
      <label title="Score volume">
        <Volume2 size={16} />
        <input
          aria-label="Score volume"
          type="range"
          min="0"
          max="1"
          step=".01"
          value={volume}
          onChange={(e) => level(e.target.valueAsNumber)}
        />
      </label>
    </div>
  )
}
