import { useEffect, useRef, useState } from 'react'
import { barAt, clamp, media, midi, tied, timeAt, type Project, type Report } from './model'
export type Source = 'audio' | 'voice' | 'ensemble' | 'score' | 'youtube' | 'violin1' | 'violin2'
export const sourceNames = {
  audio: 'Source audio',
  voice: 'Vocal stem',
  ensemble: 'Ensemble stem',
  violin1: 'Violin I estimate',
  violin2: 'Violin II estimate',
  score: 'Score synth',
  youtube: 'YouTube',
}
type Event = { start: number; end: number; pitch: number; voice: number }
export function events(p: Project, r: Report) {
  const all: Event[] = []
  const last: (Event | undefined)[] = []
  p.bars.forEach((bar, i) => {
    // A repeated pitch alone is never a tie. Merge only at the marked
    // boundary, leaving subdivisions of ornaments and keyboard attacks intact.
    const incoming = bar.parts.map((part, v) => {
      const links = new Map<number, number>()
      let tick = 0
      part.forEach((n, j) => {
        const prev = j ? part[j - 1] : p.bars[i - 1]?.parts[v].at(-1)
        if (tied(prev, n)) links.set(tick + (n.shift ?? 0), midi(n.p))
        tick += n.d
      })
      return links
    })
    for (const [voice, tick, d, pitch] of r.performance[i]) {
      const start = timeAt(p, i, tick),
        end = timeAt(p, i, tick + d)
      const prev = last[voice]
      if (prev?.pitch === pitch && incoming[voice].get(tick) === pitch && Math.abs(prev.end - start) < 1e-6) {
        prev.end = end
      } else {
        const event = { voice, pitch, start, end }
        all.push(event)
        last[voice] = event
      }
    }
    for (const [tick, d, pitch] of r.keyboard_events[i]) {
      all.push({ voice: 4, pitch, start: timeAt(p, i, tick), end: timeAt(p, i, tick + d) })
    }
  })
  return all.sort((a, b) => a.start - b.start)
}

// A small lookahead queue lets edits and changes of mix take effect immediately.
class Ensemble {
  ctx = new AudioContext()
  output = this.ctx.createGain()
  gains = Array.from({ length: 4 }, () => this.ctx.createGain())
  waves = new Map<number, PeriodicWave>()
  queued = new Set<OscillatorNode>()
  constructor() {
    const compressor = this.ctx.createDynamicsCompressor()
    this.gains.forEach((g) => g.connect(this.output))
    this.output.connect(compressor).connect(this.ctx.destination)
  }
  stop() {
    this.queued.forEach((o) => o.stop())
    this.queued.clear()
  }
  note(e: Event, tuning: number, now: number) {
    const start = this.ctx.currentTime + Math.max(0, e.start - now),
      duration = Math.max(0.025, e.end - Math.max(now, e.start))
    const v = e.voice,
      f = tuning * 2 ** ((e.pitch - 69) / 12)
    const osc = this.ctx.createOscillator(),
      gain = this.ctx.createGain()
    const key = v === 0 ? e.pitch : 128 + v
    if (!this.waves.has(key)) {
      const harmonics = Float32Array.from({ length: 28 }, (_, h) => {
        if (!h) return 0
        if (v === 0)
          return (
            (0.22 +
              1.4 * Math.exp(-(((f * h - 760) / 260) ** 2)) +
              0.48 * Math.exp(-(((f * h - 1180) / 170) ** 2)) +
              0.2 * Math.exp(-(((f * h - 2700) / 400) ** 2))) /
            h ** 0.96
          )
        if (v === 4) return Math.sin(h * 0.42) / h ** 0.9
        return (1 + 0.22 * Math.sin(h * 1.4)) / h ** (v === 3 ? 1.2 : 0.92)
      })
      this.waves.set(key, this.ctx.createPeriodicWave(new Float32Array(harmonics.length), harmonics))
    }
    osc.setPeriodicWave(this.waves.get(key)!)
    osc.frequency.value = f
    osc.connect(gain).connect(this.gains[Math.min(v, 3)])
    const amp = [0.31, 0.17, 0.15, 0.26, 0.14][v],
      attack = Math.min(duration / 3, [0.065, 0.043, 0.045, 0.04, 0.005][v])
    gain.gain.setValueAtTime(0.0001, start)
    gain.gain.linearRampToValueAtTime(amp, start + attack)
    gain.gain.exponentialRampToValueAtTime(
      amp * (v === 4 ? Math.exp(-Math.min(duration * 3, 8)) : 0.8),
      start + duration * 0.92
    )
    gain.gain.exponentialRampToValueAtTime(0.0001, start + duration + 0.11)
    if (v < 4) {
      const lfo = this.ctx.createOscillator(),
        depth = this.ctx.createGain()
      lfo.frequency.value = [5.3, 5.9, 5.6, 4.9][v]
      depth.gain.setValueAtTime(0, start)
      depth.gain.linearRampToValueAtTime([16, 6, 5, 3][v], start + 0.19)
      lfo.connect(depth).connect(osc.detune)
      lfo.start(start)
      lfo.stop(start + duration + 0.12)
    }
    osc.start(start)
    osc.stop(start + duration + 0.12)
    this.queued.add(osc)
    osc.onended = () => this.queued.delete(osc)
  }
}

export function useTransport(p: Project, r: Report, onError: (e: string) => void) {
  const [source, setSource] = useState<Source>('audio')
  const [time, setTime] = useState(p.id === 'study' ? p.starts[7] + 1.12 : 0)
  const [playing, play] = useState(false),
    [volume, setVolume] = useState(0.7),
    [loop, setLoop] = useState(false)
  const [mute, setMute] = useState<number[]>([]),
    [solo, setSolo] = useState<number[]>([])
  const [ready, setReady] = useState(false)
  const synth = useRef<Ensemble | null>(null),
    audio = useRef<HTMLAudioElement>(null),
    yt = useRef<any>(null)
  const current = useRef(time),
    restart = useRef(0),
    loopBar = useRef(0)
  const bar = barAt(p, time)
  const total = source === 'score' ? p.starts.at(-1)! : p.duration
  function videoFallback(reason: string) {
    // Stay paused at the last known score time and keep the link for a retry.
    play(false)
    setReady(false)
    setSource('audio')
    onError(reason + ' Switched to local audio. Press Play to resume.')
  }
  function seek(t: number) {
    const value = clamp(t, 0, total)
    restart.current++
    current.current = value
    loopBar.current = barAt(p, value)
    setTime(value)
    if (source === 'youtube' && ready && yt.current) {
      const position = Math.max(0, value + p.offset)
      // In the cued state seekTo starts the player, even for a paused bar change.
      if (!playing && yt.current.getPlayerState() !== 2) yt.current.cueVideoById(p.video, position)
      else yt.current.seekTo(position, true)
    }
  }
  function toggle() {
    if (!playing) {
      if (current.current >= total - 0.01) seek(0)
      if (source === 'score') {
        synth.current ??= new Ensemble()
        void synth.current.ctx.resume()
      }
      if (source === 'youtube' && !ready) {
        onError('The YouTube player is still loading.')
        return
      }
    }
    play(!playing)
  }
  const change = (s: Source) => {
    play(false)
    setSource(s)
    if (s !== 'score' && current.current >= p.duration) seek(0)
  }
  const mix = (i: number, soloing: boolean) => {
    if (source !== 'score') change('score')
    const list = soloing ? solo : mute
    ;(soloing ? setSolo : setMute)(list.includes(i) ? list.filter((x) => x !== i) : [...list, i])
  }
  const audible = (v: number) => !mute.includes(v) && (!solo.length || solo.includes(v))
  useEffect(() => {
    if (audio.current) audio.current.volume = volume
    if (ready) yt.current?.setVolume(100 * volume)
    if (synth.current) {
      synth.current.output.gain.value = volume
      synth.current.gains.forEach((g, v) => (g.gain.value = audible(v) ? 1 : 0))
    }
  }, [volume, mute, solo, ready, playing, source])
  useEffect(() => {
    if (source !== 'youtube' || !p.video) return
    const w = window as any
    let gone = false
    const host = document.getElementById('yt-host')!
    function fallback(reason: string) {
      if (gone) return
      gone = true
      if (!w.YT?.Player) document.querySelector('#yt-script')?.remove()
      videoFallback(reason)
    }
    const deadline = window.setTimeout(() => fallback('YouTube took too long to connect.'), 10000)
    const init = () => {
      if (gone || yt.current) return
      // The iframe API replaces its host. Keep React's container intact for offset edits.
      const child = document.createElement('div')
      host.replaceChildren(child)
      try {
        yt.current = new w.YT.Player(child, {
          videoId: p.video,
          playerVars: { playsinline: 1, origin: location.origin },
          events: {
            onReady: (ev: any) => {
              if (gone) return
              ev.target.cueVideoById(p.video, Math.max(0, current.current + p.offset))
              window.clearTimeout(deadline)
              setReady(true)
            },
            onStateChange: (ev: any) => {
              if (gone) return
              if (ev.data === 1) play(true)
              if (ev.data === 2 || ev.data === 0) {
                play(false)
                setTime((current.current = clamp(ev.target.getCurrentTime() - p.offset, 0, p.duration)))
              }
            },
            onError: () => {
              fallback('YouTube could not play this video.')
            },
            onAutoplayBlocked: () => fallback('Video playback was blocked.'),
          },
        })
      } catch {
        fallback('Unable to open the YouTube player.')
      }
    }
    if (w.YT?.Player) init()
    else {
      w.onYouTubeIframeAPIReady = init
      const script = document.querySelector<HTMLScriptElement>('#yt-script')
      const s = script ?? document.createElement('script')
      s.onerror = () => {
        s.remove()
        fallback('Could not reach YouTube.')
      }
      if (!script) {
        s.id = 'yt-script'
        s.src = 'https://www.youtube.com/iframe_api'
        document.head.appendChild(s)
      }
    }
    return () => {
      gone = true
      window.clearTimeout(deadline)
      if (w.onYouTubeIframeAPIReady === init) delete w.onYouTubeIframeAPIReady
      yt.current?.destroy?.()
      yt.current = null
      setReady(false)
    }
  }, [source, p.video, p.offset])
  useEffect(() => {
    if (!playing || !audio.current) return
    const player = audio.current,
      score = synth.current,
      video = yt.current
    const queue = source === 'score' ? events(p, r) : []
    let raf = 0,
      serial = -1,
      origin = 0,
      next = 0,
      cancelled = false,
      last = 0
    let lastVideo = -1,
      lastMotion = performance.now()
    const run = () => {
      if (serial !== restart.current) {
        serial = restart.current
        if (source === 'score' && score) {
          score.stop()
          origin = score.ctx.currentTime - current.current
          next = queue.findIndex((n) => n.end > current.current)
          if (next < 0) next = queue.length
        } else if (source === 'youtube') {
          if (!ready || !video) return
          lastMotion = performance.now()
          if (current.current + p.offset < 0) {
            videoFallback('This part starts before the linked video.')
            return
          }
          if (video.getPlayerState() !== 1) video.seekTo(current.current + p.offset, true)
          video.playVideo()
        } else {
          player.currentTime = current.current
          player.play().catch(() => {
            if (!cancelled) {
              play(false)
              onError('Unable to play this file. Check the local audio source.')
            }
          })
        }
      }
      let t: number
      if (source === 'score' && score) {
        t = score.ctx.currentTime - origin
        while (next < queue.length && queue[next].start < t + 0.18) {
          const note = queue[next++]
          if (note.end > t) score.note(note, p.tuning, t)
        }
      } else if (source === 'youtube') {
        const position = video.getCurrentTime()
        const advancing = video.getPlayerState() === 1 && Number.isFinite(position)
        if (advancing && lastVideo !== position) {
          lastMotion = performance.now()
          lastVideo = position
        }
        if (performance.now() - lastMotion > 12000) {
          videoFallback('YouTube playback stalled.')
          return
        }
        // Hold the current bar while the iframe reports a stale position during buffering.
        t = advancing ? clamp(position - p.offset, 0, p.duration) : current.current
      } else t = player.ended ? total : player.currentTime
      if (loop && t >= Math.min(total, p.starts[loopBar.current + 1]) - 0.004) {
        seek(p.starts[loopBar.current])
      } else if (t >= total - 0.001) {
        setTime((current.current = total))
        play(false)
        return
      } else {
        current.current = t
        if (performance.now() - last > 28) {
          last = performance.now()
          setTime(t)
        }
      }
      raf = requestAnimationFrame(run)
    }
    run()
    return () => {
      cancelled = true
      cancelAnimationFrame(raf)
      player.pause()
      score?.stop()
      if (yt.current === video) video?.pauseVideo?.()
    }
  }, [playing, source, loop, p, r, ready, total])
  useEffect(
    () => () => {
      synth.current?.ctx.close()
    },
    []
  )
  const file = ['voice', 'ensemble', 'violin1', 'violin2'].includes(source) ? source : 'audio'
  return {
    audio,
    src: media(p, file + '.wav'),
    ready,
    time,
    total,
    bar,
    playing,
    toggle,
    stop: () => play(false),
    seek,
    volume,
    setVolume,
    loop,
    toggleLoop: () => {
      loopBar.current = bar
      setLoop(!loop)
    },
    source,
    change,
    mute,
    solo,
    mix,
    audible,
  }
}
export type Transport = ReturnType<typeof useTransport>
