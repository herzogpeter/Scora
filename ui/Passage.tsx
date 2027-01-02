import { useEffect, useRef, useState } from 'react'
import { Play, Square } from 'lucide-react'
import type { EnsembleContext } from './Ensemble'
import { lengthOf, type EnsembleScore, type PlayedNote } from './ensembleTypes'
import { json, request, send } from './model'
import { warp } from './ensembleTiming'
import { schedule, type Performance, type Take } from './passageAudio'
import { clicks, interval } from './passageTiming'
import './passage.css'

type Source = 'mix' | 'draft' | 'click' | 'both'
type Part = { name: string; source: Source; reading: EnsembleScore }

type Props = {
  compact?: boolean
  performance?: Performance
  ctx: EnsembleContext
  alternative?: EnsembleScore
  pulse?: boolean
  count?: number
  bounds?: { start: number; end: number }
  label?: string
}
type Session = { audio: AudioContext; ctrl: AbortController; frame?: number }

// Mix, synth and clicks share one sample clock. Each restart uses the same
// absolute interval, even when the other reading changes the number of bars.
export function Passage({
  ctx,
  alternative,
  pulse = false,
  performance,
  count,
  bounds,
  label = 'Preview',
  compact = false,
}: Props) {
  const { score, index } = ctx
  const range = interval(score, index, count)
  const from = Math.max(range.from, bounds?.start ?? range.from)
  const to = Math.min(range.to, bounds?.end ?? range.to)
  const [mode, setMode] = useState<Source>(score.audio ? 'mix' : 'draft')
  const [phase, setPhase] = useState('')
  const [solo, isolate] = useState(false)
  const staff = solo ? ctx.track.id : ''
  const [playing, setPlaying] = useState('')
  const active = useRef<Session | null>(null)
  const progress = useRef<HTMLDivElement>(null)
  function stop() {
    const session = active.current
    if (!session) return
    active.current = null
    session.ctrl.abort()
    ctx.playhead?.(null)
    if (session.frame !== undefined) cancelAnimationFrame(session.frame)
    void session.audio.close()
    if (progress.current) progress.current.style.transform = 'scaleX(0)'
    setPlaying('')
    setPhase('')
    ctx.passageTime?.current?.(null)
  }
  useEffect(() => {
    function interrupt(e: Event) {
      if ((e as CustomEvent).detail !== 'stopped') stop()
    }
    window.addEventListener('scora-play', interrupt)
    return () => {
      window.removeEventListener('scora-play', interrupt)
      stop()
    }
  }, [score, from, to, alternative, performance, mode, staff])

  async function play(key: string, parts: Part[]) {
    stop()
    if (playing === key) return
    window.dispatchEvent(new CustomEvent('scora-play', { detail: 'passage' }))
    const ctrl = new AbortController()
    const signal = ctrl.signal
    try {
      const audio = new AudioContext()
      const session: Session = { audio, ctrl }
      active.current = session
      setPlaying(key)
      setPhase('Preparing…')
      // Start during the click gesture, then hold the audio clock while building
      // the graph. Even a dense passage starts after all its notes are ready.
      await audio.resume()
      if (signal.aborted) return
      await audio.suspend()
      if (signal.aborted) return
      const range = '?start=' + from + '&end=' + to
      let buffer: AudioBuffer | undefined
      const takes: Take[] = []
      for (const { name, reading, source } of parts) {
        const take: Take = { name, pulse: pulse ? reading : undefined }
        if (source === 'mix' || source === 'both') {
          if (!buffer) {
            const clip = await request('ensemble/excerpt/' + score.id + range, { signal })
            const bytes = await clip.arrayBuffer()
            if (signal.aborted) return
            buffer = await audio.decodeAudioData(bytes)
            if (signal.aborted) return
          }
          take.recording = buffer
        }
        if (source === 'draft' || source === 'both') {
          if (name === label && performance) take.plan = performance
          else {
            const { events } = await json<{ events: PlayedNote[] }>('ensemble/plan' + range, {
              ...send(reading),
              signal,
            })
            if (signal.aborted) return
            take.plan = { events, tracks: reading.tracks, tuning: reading.tuning }
          }
          if (staff) {
            if (!take.plan.tracks.some((t) => t.id === staff))
              throw Error('This staff is absent from the other reading.')
            take.plan = { ...take.plan, events: take.plan.events.filter((n) => n.track === staff) }
          }
        }
        takes.push(take)
      }
      const position = schedule(audio, takes, from, to)
      await audio.resume()
      let last = ''
      function mark() {
        if (signal.aborted) return
        const state = position(audio.currentTime)
        if (!state) return stop()
        const bar = score.bars[index]
        const title = state.gap ? 'Next…' : state.name
        if (last !== title) {
          last = title
          setPhase(title)
        }
        ctx.passageTime?.current?.(state.gap ? null : state.at)
        ctx.playhead?.(
          !state.gap && state.at < bar.end
            ? warp(bar, (lengthOf(bar.meter) * (state.at - bar.start)) / (bar.end - bar.start), true)
            : null
        )
        if (progress.current) progress.current.style.transform = 'scaleX(' + state.fraction + ')'
        session.frame = requestAnimationFrame(mark)
      }
      mark()
    } catch (e) {
      if (!signal.aborted) {
        stop()
        ctx.warn('Comparison unavailable. ' + (e as Error).message)
      }
    }
  }

  const draft: Part = {
    name: pulse ? 'Current' : compact ? 'Before' : 'Draft',
    reading: score,
    source: pulse ? mode : 'draft',
  }
  const mix: Part = { name: 'Recording', reading: score, source: 'mix' }
  const other: Part | undefined =
    alternative || performance
      ? { name: label, reading: alternative ?? score, source: draft.source }
      : undefined
  const pair = other ? [draft, other] : !pulse && score.audio ? [mix, draft] : undefined
  function button({ name, reading, source }: Part, sequence?: Part[]) {
    const on = playing === name
    return (
      <button
        type="button"
        className="outlined"
        aria-pressed={on}
        aria-label={(on ? 'Stop ' : 'Hear ') + name}
        onClick={() => void play(name, sequence ?? [{ name, reading, source }])}
      >
        {on ? <Square /> : <Play />}
        {name}
      </button>
    )
  }
  function ruler(reading: EnsembleScore, name: string) {
    return (
      <div className="ens-ruler" aria-label={name + ' pulse'}>
        <small>{name}</small>
        <div>
          {clicks(reading, from, to).map(({ beat, at, bar }) => (
            <i
              key={bar + '-' + beat}
              data-accent={!beat}
              title={'Bar ' + (bar + 1) + ' · ' + at.toFixed(3) + ' s'}
              style={{ left: ((at - from) / (to - from)) * 100 + '%' }}
            />
          ))}
        </div>
      </div>
    )
  }
  return (
    <div className="ens-passage">
      {!pulse && !compact && score.tracks.length > 1 && (
        <label className="ens-check">
          <input type="checkbox" checked={solo} onChange={(e) => isolate(e.target.checked)} />
          Solo draft · {ctx.track.name} (recording stays full)
        </label>
      )}
      {pulse && (
        <>
          {ruler(score, 'Current')}
          {alternative && ruler(alternative, label)}
          <select
            aria-label="Pulse accompaniment"
            value={mode}
            onChange={(e) => setMode(e.target.value as Source)}
          >
            {score.audio && <option value="mix">Recording + click</option>}
            <option value="draft">Draft + click</option>
            <option value="click">Click only</option>
          </select>
        </>
      )}
      <div className="ens-stack">
        {!pulse && score.audio && button(mix)}
        {button(draft)}
        {other && button(other)}
        {!compact && !pulse && score.audio && button({ name: 'Together', reading: score, source: 'both' })}
        {!compact &&
          !pulse &&
          score.audio &&
          other &&
          button({ ...other, name: label + ' + recording' }, [{ ...other, source: 'both' }])}
        {!compact && pair && button({ ...draft, name: pair.map((p) => p.name).join(' → ') }, pair)}
      </div>
      <div className="ens-play-progress">
        <div ref={progress} />
      </div>
      <small role="status">
        {phase && <strong>{phase} · </strong>}
        {from.toFixed(2)}–{to.toFixed(2)} s ·{' '}
        {pulse ? 'High clicks mark downbeats' : 'Same start for each listen'}
      </small>
    </div>
  )
}
