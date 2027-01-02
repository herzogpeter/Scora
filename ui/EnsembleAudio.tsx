import { useEffect, useMemo, useRef, useState } from 'react'
import { Pause, Play, Repeat, Minus, Plus, ChevronUp, ChevronDown } from 'lucide-react'
import type { EnsembleContext } from './Ensemble'
import { lengthOf } from './ensembleTypes'
import { barAt, pulses } from './passageTiming'
import { warp } from './ensembleTiming'
import { clamp, colors, json, position, time } from './model'

const labels: Record<string, string> = {
  'audio.wav': 'Mix',
  'source.flac': 'Original rate · stereo',
  'bass.wav': 'Bass',
  'drums.wav': 'Drums',
  'other.wav': 'Other',
  'vocals.wav': 'Vocals',
  'voice.wav': 'Voice',
  'ensemble.wav': 'Ensemble',
  'section-strings.wav': 'Strings',
  'section-woodwinds.wav': 'Woodwinds',
  'section-brass.wav': 'Brass',
  'section-percussion.wav': 'Percussion',
  'section-voices.wav': 'Voices',
  'section-residual.wav': 'Residual',
}
export function EnsembleAudio({ ctx }: { ctx: EnsembleContext }) {
  const { score, index, track, warn } = ctx
  const bars = score.bars,
    bar = bars[index]
  function sourceName(name: string) {
    const id = name.match(/^part-([a-zA-Z0-9_-]+)\.wav$/)?.[1]
    return id ? (score.tracks.find((t) => t.id === id)?.name ?? id) : labels[name]
  }
  const media = 'ensemble/media/' + score.id + '/'
  const src = '/api/' + media
  const player = useRef<HTMLAudioElement>(null)
  const [sources, list] = useState(['audio.wav'])
  const [source, setSource] = useState('audio.wav')
  const switching = useRef<{ name: string; at: number; resume: boolean } | null>(null)
  const [waiting, wait] = useState(false)
  function switchSource(name: string) {
    const p = player.current
    if (!p || name === source) return
    window.dispatchEvent(new CustomEvent('scora-play', { detail: 'seek' }))
    switching.current = {
      name,
      at: switching.current?.at ?? (p.readyState ? p.currentTime : recorded),
      resume: switching.current?.resume ?? !p.paused,
    }
    wait(true)
    p.pause()
    play(false)
    setSource(name)
  }
  const [recorded, current] = useState(bar.start)
  const [audition, compareAt] = useState<number | null>(null)
  const seconds = audition ?? recorded
  useEffect(() => {
    const target = ctx.passageTime
    if (!target) return
    target.current = compareAt
    return () => {
      target.current = null
    }
  }, [ctx.passageTime])
  const [duration, total] = useState(bars.at(-1)!.end)
  const [playing, play] = useState(false),
    [loop, repeat] = useState(false),
    [open, expand] = useState(false)
  const selection = ctx.passage
  const [span, zoom] = useState(10)
  const [overlay, trace] = useState<'all' | 'staff' | 'off'>('all')
  const [peaks, draw] = useState<number[]>([])
  const [rate, speed] = useState(1)
  const following = useRef(-1)
  const interrupted = useRef(false)
  const latest = useRef(ctx)
  latest.current = ctx
  function mark(t: number) {
    current(t)
    const c = latest.current,
      b = c.score.bars[c.index]
    const q = (lengthOf(b.meter) * (t - b.start)) / (b.end - b.start)
    if (!interrupted.current)
      c.playhead?.(q < -1e-4 || q > lengthOf(b.meter) ? null : warp(b, Math.max(0, q), true))
  }
  function follow(t: number) {
    const i = latest.current.index
    t += 1e-6 // HTML audio rounds seeks down to the nearest microsecond.
    if (t < bars[i].start || t >= bars[i].end) {
      let a = 0,
        b = bars.length
      while (a + 1 < b) {
        const mid = (a + b) >> 1
        if (bars[mid].start <= t) a = mid
        else b = mid
      }
      if (a !== i) {
        following.current = a
        latest.current.go(a)
      }
    }
    mark(t)
  }
  function seek(t: number) {
    window.dispatchEvent(new CustomEvent('scora-play', { detail: 'seek' }))
    const v = clamp(t, 0, duration)
    if (switching.current) switching.current.at = v
    else if (player.current) player.current.currentTime = v
    follow(v)
  }
  function toggle() {
    const p = player.current
    if (!p) return
    if (!p.paused) {
      p.pause()
      return
    }
    if (p.ended || p.currentTime >= duration - 0.002) seek(bars[0].start)
    window.dispatchEvent(new CustomEvent('scora-play', { detail: 'recording' }))
    void p.play().catch((e) => {
      if (e.name !== 'AbortError') warn('Could not play this recording.')
    })
  }
  useEffect(() => {
    const ctrl = new AbortController()
    json<string[]>('ensemble/sources/' + score.id, { signal: ctrl.signal })
      .then((data) => {
        if (!ctrl.signal.aborted)
          list(data.filter((name) => Object.hasOwn(labels, name) || /^part-[a-zA-Z0-9_-]+\.wav$/.test(name)))
      })
      .catch(() => {})
    json<number[]>(media + 'peaks.json', { signal: ctrl.signal })
      .then(draw)
      .catch(() => draw([]))
    function interrupt(e: Event) {
      if ((e as CustomEvent).detail === 'seek') return
      interrupted.current = (e as CustomEvent).detail === 'score'
      if (interrupted.current || (e as CustomEvent).detail === 'passage') {
        if (switching.current) switching.current.resume = false
        player.current?.pause()
        latest.current.playhead?.(null)
      }
    }
    window.addEventListener('scora-play', interrupt)
    return () => {
      ctrl.abort()
      player.current?.pause()
      window.removeEventListener('scora-play', interrupt)
    }
  }, [media])
  useEffect(() => {
    const p = player.current!
    if (following.current !== index) {
      if (switching.current) switching.current.at = bar.start
      else if (p.readyState > 0) p.currentTime = bar.start
    }
    following.current = -1
    mark(switching.current?.at ?? (p.readyState > 0 ? p.currentTime : bar.start))
  }, [index, bar.start, bar.end])
  useEffect(() => {
    if (!playing) return
    const p = player.current!
    let id = 0
    function animate() {
      if (p !== player.current || switching.current || p.paused) return
      const c = latest.current,
        b = c.score.bars[c.index]
      if (loop && p.currentTime >= Math.min(b.end, p.duration) - 0.006) p.currentTime = b.start
      follow(p.currentTime)
      id = requestAnimationFrame(animate)
    }
    id = requestAnimationFrame(animate)
    return () => cancelAnimationFrame(id)
  }, [playing, loop, bars])
  const width = Math.min(span, duration)
  const start = clamp((bar.start + bar.end - width) / 2, 0, duration - width)
  const left = clamp(
    seconds < start || seconds > start + width ? seconds - width / 2 : start,
    0,
    duration - width
  )
  const points = useMemo(
    () =>
      Array.from({ length: 1000 }, (_, i) => {
        let max = 0
        for (let k = Math.floor((i * peaks.length) / 1000); k < ((i + 1) * peaks.length) / 1000; k++)
          max = Math.max(max, peaks[k] ?? 0)
        return 'M' + i + ' ' + (16 - max / 17) + 'v' + (2 * max) / 17
      }).join(' '),
    [peaks]
  )
  const chart = useMemo(() => {
    if (!open) return null
    const x = (s: number) => ((s - left) * 1000) / width
    const ids = new Map(score.tracks.map((t, i) => [t.id, i]))
    const view = bars.flatMap((b, i) => (b.start < left + width && b.end > left ? [{ b, i }] : []))
    return (
      <>
        <rect width="1000" height="150" fill="#0f1119" />
        <image
          href={src + 'spectrum.png'}
          x={x(0)}
          width={(duration * 1000) / width}
          height="150"
          preserveAspectRatio="none"
          opacity=".75"
          style={{ filter: 'sepia(.85) hue-rotate(223deg) saturate(3)' }}
        />
        {view.map(({ b, i }) => (
          <g key={i}>
            <path stroke="#cdc5ed88" strokeDasharray="4 4" d={'M' + x(b.start) + ' 0v150'} />
            {pulses(b)
              .slice(1)
              .map(({ at }, k) => (
                <path
                  key={k}
                  className="ens-pulse"
                  stroke="#cdc5ed55"
                  strokeDasharray="1 5"
                  d={'M' + x(at) + ' 18v132'}
                />
              ))}
            <text x={x(b.start) + 5} y={15} fill="#fdf7ff" fontSize="12">
              {i + 1}
            </text>
            {overlay !== 'off' &&
              b.notes.map((n) => {
                if (
                  (overlay === 'staff' && n.track !== track.id) ||
                  score.tracks[ids.get(n.track)!].family === 'drums'
                )
                  return null
                const at = (t: number) => x(b.start + (warp(b, t) * (b.end - b.start)) / lengthOf(b.meter))
                const y = (96 - n.pitch - n.cents / 100) * 2.5
                return (
                  <line
                    key={n.id}
                    x1={at(n.start + n.offset)}
                    x2={at(n.start + n.duration)}
                    y1={y}
                    y2={y}
                    stroke={colors[ids.get(n.track)! % 4]}
                    opacity={n.track === track.id ? 0.99 : 0.53}
                    strokeWidth={n.track === track.id ? 2.7 : 1.5}
                  />
                )
              })}
          </g>
        ))}
        {[84, 72, 60, 48, 36].map((p) => (
          <text key={p} x={5} y={Math.min(146, (96 - p) * 2.5)} fill="#ded7ee" fontSize="10">
            C{p / 12 - 1}
          </text>
        ))}
      </>
    )
  }, [open, score, track.id, left, width, duration, overlay])
  return (
    <div className="ens-audio">
      <audio
        preload="auto"
        ref={player}
        key={source}
        src={src + source}
        onLoadedMetadata={(e) => {
          const p = e.currentTarget,
            pending = switching.current
          if (p !== player.current || (pending && pending.name !== source)) return
          switching.current = null
          wait(false)
          total(p.duration)
          p.playbackRate = rate
          p.currentTime = Math.min(pending?.at ?? bar.start, p.duration)
          mark(p.currentTime)
          if (pending?.resume && !interrupted.current)
            void p.play().catch((e) => {
              if (p === player.current && e.name !== 'AbortError')
                warn('Press Play to resume the selected stem.')
            })
        }}
        onPlay={(e) => {
          if (e.currentTarget === player.current) play(true)
        }}
        onPause={(e) => {
          if (e.currentTarget === player.current) play(false)
        }}
        onEnded={() => {
          if (loop && player.current) {
            seek(bar.start)
            void player.current.play().catch(() => play(false))
          }
        }}
        onError={(e) => {
          if (e.currentTarget !== player.current) return
          if (source !== 'audio.wav') {
            switchSource('audio.wav')
            warn('That stem could not be opened. Switching back to the mix.')
          } else {
            switching.current = null
            wait(false)
            warn('The original recording could not be opened.')
          }
        }}
      />
      <div className="ens-audio-row">
        {sources.length > 1 && (
          <select
            className={score.profile === 'orchestra' ? 'ens-source ens-orchestra-source' : 'ens-source'}
            aria-label="Recording source"
            title={
              source.startsWith('section-')
                ? 'Estimated section. The waveform and spectrum show the full mix.'
                : 'Listen to one part. The waveform and spectrum show the full mix.'
            }
            value={source}
            onChange={(e) => switchSource(e.target.value)}
          >
            {sources
              .filter((name) => !name.startsWith('section-'))
              .map((name) => (
                <option key={name} value={name}>
                  {sourceName(name)}
                </option>
              ))}
            {sources.some((name) => name.startsWith('section-')) && (
              <optgroup label="Estimated sections">
                {sources
                  .filter((name) => name.startsWith('section-'))
                  .map((name) => (
                    <option key={name} value={name}>
                      {sourceName(name)}
                    </option>
                  ))}
              </optgroup>
            )}
          </select>
        )}
        <button
          className="icon"
          disabled={waiting}
          aria-label={playing ? 'Pause recording' : 'Play recording'}
          onClick={toggle}
        >
          {playing ? <Pause /> : <Play />}
        </button>
        <button
          className="icon"
          aria-label="Loop recording bar"
          aria-pressed={loop}
          onClick={() => repeat(!loop)}
        >
          <Repeat />
        </button>
        <small>
          {time(seconds)} / {time(duration)}
        </small>
        <div className="ens-wave">
          <svg viewBox="0 0 1000 32" preserveAspectRatio="none">
            {selection && (
              <rect
                data-selection="true"
                x={(1000 * bars[selection.index].start) / duration}
                y={0}
                height={32}
                width={
                  (1000 * (bars[selection.index + selection.count - 1].end - bars[selection.index].start)) /
                  duration
                }
                fill="#aa8cff50"
                stroke="#c2afff"
                strokeWidth={2}
              />
            )}
            <path d={points} stroke="#877bb5" strokeWidth="1" />
            <path d={'M' + (1000 * seconds) / duration + ' 0v32'} stroke="white" strokeWidth={3} />
          </svg>
          <input
            type="range"
            aria-label="Recording position"
            title="Seek in recording · Shift-click to select from the current bar"
            onPointerDown={(e) => {
              if (e.shiftKey && ctx.fix && !selection) {
                e.preventDefault()
                const end = barAt(score, position(e.clientX, e.currentTarget) * duration)
                if (Math.abs(end - index) > 7) return warn('Choose up to eight consecutive bars.')
                ctx.fix({ index: Math.min(index, end), count: 1 + Math.abs(end - index), action: 'review' })
              }
            }}
            min={0}
            max={duration}
            step="0.01"
            value={Math.min(seconds, duration)}
            onChange={(e) => seek(e.target.valueAsNumber)}
          />
        </div>
        <select
          aria-label="Recording speed"
          value={rate}
          onChange={(e) => {
            speed(+e.target.value)
            player.current!.playbackRate = +e.target.value
          }}
        >
          {[0.5, 0.75, 1, 1.25, 1.5].map((x) => (
            <option key={x} value={x}>
              {x}×
            </option>
          ))}
        </select>
        {open && (
          <>
            <select
              className="ens-pitches"
              aria-label="Pitch overlay"
              value={overlay}
              onChange={(e) => trace(e.target.value as typeof overlay)}
            >
              <option value="all">All pitches</option>
              <option value="staff">This staff</option>
              <option value="off">No overlay</option>
            </select>
            <button
              className="icon"
              aria-label="Zoom out recording"
              disabled={span >= duration}
              onClick={() => zoom(Math.min(duration, span * 2))}
            >
              <Minus />
            </button>
            <button
              className="icon"
              aria-label="Zoom in recording"
              disabled={width <= 0.5}
              onClick={() => zoom(Math.max(0.5, width / 2))}
            >
              <Plus />
            </button>
          </>
        )}
        <button className="ens-quiet" aria-expanded={open} onClick={() => expand(!open)}>
          Spectrogram {open ? <ChevronUp /> : <ChevronDown />}
        </button>
      </div>
      {open && (
        <svg
          className="ens-spectrum"
          aria-label="Recording spectrogram"
          viewBox="0 0 1000 150"
          preserveAspectRatio="none"
          onPointerDown={(e) => seek(left + position(e.clientX, e.currentTarget) * width)}
        >
          {chart}
          {source !== 'audio.wav' && (
            <text textAnchor="end" x={990} y={144} fill="#fff" fontSize="11">
              Full mix · Listening to {sourceName(source)}
            </text>
          )}
          <path d={'M' + (1000 * (seconds - left)) / width + ' 0v150'} stroke="white" strokeWidth={1.3} />
        </svg>
      )}
    </div>
  )
}
