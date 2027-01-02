import { useEffect, useRef, useState } from 'react'
import { Headphones, Play, Square } from 'lucide-react'
import { request, time } from './model'
import type { Job } from './AstraDesk'
import './firstListen.css'

export type Sample = { duration: number; notes: number; flagged: number }
export type Signals = {
  checked: boolean
  stable: boolean | null
  timing: boolean | null
  matched: number | null
  compared: number | null
  reassigned: number | null
}

type Take = 'original' | 'draft'

// Each click starts the same interval from the beginning. Polls and new versions
// never interrupt the current take. Closing the session also cancels pending loads.
function Audition({ path, notes }: { path: string; notes: number }) {
  const session = useRef<{ audio: AudioContext; ctrl: AbortController } | null>(null)
  const [take, select] = useState<Take>()
  const [playing, play] = useState<{ path: string; seconds: number }>()
  const [error, fail] = useState('')
  function stop() {
    const current = session.current
    if (!current) return
    session.current = null
    current.ctrl.abort()
    void current.audio.close()
    select(undefined)
    play(undefined)
  }
  useEffect(() => stop, [])
  async function listen(kind: Take) {
    stop()
    fail('')
    if (kind === take) return
    const ctrl = new AbortController()
    try {
      const audio = new AudioContext()
      session.current = { audio, ctrl }
      select(kind)
      await audio.resume()
      const response = await request(path + kind, { signal: ctrl.signal, cache: 'no-store' })
      const clip = await audio.decodeAudioData(await response.arrayBuffer())
      if (ctrl.signal.aborted) return
      const source = audio.createBufferSource()
      source.buffer = clip
      source.connect(audio.destination)
      source.onended = () => {
        if (!ctrl.signal.aborted) stop()
      }
      source.start()
      play({ path, seconds: clip.duration })
    } catch (e) {
      if (!ctrl.signal.aborted) {
        stop()
        fail((e as Error).message || 'Could not play this excerpt. Try again.')
      }
    }
  }
  return (
    <>
      <div className="listen-actions">
        {(['original', 'draft'] as const).map((kind) => {
          const active = kind === take
          return (
            <button
              type="button"
              key={kind}
              className="outlined"
              aria-pressed={active}
              disabled={kind === 'draft' && !notes && !active}
              onClick={() => void listen(kind)}
            >
              {active ? <Square /> : <Play />}
              {active ? 'Stop ' : 'Play '}
              {kind}
              {active && playing && (
                <span className="listen-rail" style={{ animationDuration: playing.seconds + 's' }} />
              )}
            </button>
          )
        })}
        {take && !playing && <small role="status">Loading…</small>}
        {take === 'draft' && playing && playing.path !== path && (
          <small>A newer draft is ready. Replay to hear it.</small>
        )}
      </div>
      {error && <small role="alert">{error}</small>}
    </>
  )
}

function stamp(seconds: number) {
  const s = Math.round(seconds * 1000) / 1000
  return time(s).replace(/^0(?=\d)/, '') + (s % 1 ? s.toFixed(3).slice(-4).replace(/0+$/, '') : '')
}

function Heading({ start, end }: { start: number; end: number }) {
  return (
    <h3>
      <Headphones size={17} /> First Listen{' '}
      <small>
        {stamp(start)}–{stamp(end)}
      </small>
    </h3>
  )
}

export function LocalListen({ id, start, sample }: { id: string; start: number; sample: Sample }) {
  return (
    <div className="listen-card">
      <Heading start={start} end={start + sample.duration} />
      <p role="status">
        {sample.notes
          ? sample.notes +
            (sample.notes === 1 ? ' note' : ' notes') +
            ' · ' +
            sample.flagged +
            ' flagged for review'
          : 'No notes detected. Try a busier section.'}
      </p>
      <Audition path={'ensemble/jobs/' + id + '/listen/'} notes={sample.notes} />
      <small>
        Listen for missing parts and timing. The draft uses simple tones. This test stays on this computer.
      </small>
    </div>
  )
}

type Part = Job['passages'][number]
function Findings({ part, guided }: { part: Part; guided: boolean }) {
  const s = part.signals!
  const v = part.readers[0].versions.at(-1)!
  const has = (...names: string[]) =>
    v.issues.some((issue) => issue.flags.some((flag) => names.includes(flag)))
  const flags = new Set(v.issues.map((issue) => issue.note).filter((index) => index != null)).size
  const parts = has('check instrument', 'check staff range')
  const edges = has('check attack', 'check release')
  let summary = 'Compare the draft with the recording.'
  if (!v.notes) summary = 'No notes in this draft. Check for a missed entrance.'
  else if (s.timing === false) summary = 'The first readings differ on timing. Check the beat.'
  else if (v.clock.includes('check pickup before downbeat'))
    summary = 'Check the pickup before the first downbeat.'
  else if (parts || s.reassigned) summary = 'Check which instruments are playing each line.'
  else if (s.compared && !s.matched) summary = 'The listeners heard different notes. Check the melody.'
  else if (has('uncertain'))
    summary = 'The listener marked uncertain notes. Listen for missing or extra notes.'
  else if (edges) summary = 'Check where notes begin and end.'
  else if (has('overlap or unison')) summary = 'Listen for overlapping notes or doubled parts.'
  else if (s.compared && s.matched !== s.compared)
    summary = 'Compare the melody and listen for missing notes.'
  else if (s.stable) summary = 'The last two drafts match. Listen for missing parts.'
  else if (s.timing)
    summary = 'The first readings agree on the pulse' + (guided ? ' with your guidance.' : '.')
  else if (s.stable === false) summary = 'The last revision changed the draft. Listen for differences.'

  return (
    <>
      <div aria-live="polite">
        <p>{summary}</p>
        <small>
          {v.meter} · {+v.bpm.toFixed(2)} BPM · {v.notes} {v.notes === 1 ? 'note' : 'notes'}
          {s.checked && flags > 0 && ' · ' + flags + ' flagged for review'}
        </small>
        {s.timing != null && (
          <small className="listen-agreement">
            First readings · {s.timing ? 'Pulse agrees' : 'Pulse differs'}
            {guided && ' with guidance'}
            {!!s.compared && ' · Matching notes ' + s.matched + ' of ' + s.compared}
          </small>
        )}
      </div>
      <details>
        <summary>What we heard</summary>
        {s.timing != null && (
          <small>
            First readings{guided ? ' with guidance' : ''} ·{' '}
            {part.readers
              .map((r) => {
                const d = r.versions[0]
                return d.meter + ' at ' + +d.bpm.toFixed(2) + ' BPM, downbeat +' + +d.first.toFixed(3) + ' s'
              })
              .join(' / ')}
          </small>
        )}
        {!!s.compared && (
          <small>
            Scora compares each listener with the first. A match needs the same pitch and a start within 80
            ms.
            {!!s.reassigned &&
              ' The listeners assigned different parts to ' +
                s.reassigned +
                (s.reassigned === 1 ? ' match.' : ' matches.')}
          </small>
        )}
        {s.stable != null && <small>The last two primary drafts {s.stable ? 'match.' : 'differ.'}</small>}
        <small>
          {!s.checked
            ? 'Local checks are unavailable for this version.'
            : has('local instrument evidence unavailable')
              ? 'Instrument evidence was unavailable.'
              : flags
                ? 'Review the flagged notes in the passage details.'
                : 'No local flags on this draft.'}
        </small>
        <small>
          These checks cover only this passage. Readings can share mistakes. The draft uses simple tones.
        </small>
      </details>
    </>
  )
}

export function FirstListen({ job, running }: { job: Job; running: boolean }) {
  const [selected, select] = useState<number>()
  const ready = job.passages.filter((p) => p.signals)
  const part =
    (selected != null && job.passages[selected]?.signals && job.passages[selected]) ||
    ready.find((p) => p.readers[0].versions.at(-1)?.notes) ||
    ready[0]
  if (!part)
    return running ? (
      <small>
        First Listen will be available after{' '}
        {job.options.listeners > 1
          ? 'all independent drafts of the first passage are saved'
          : 'the first draft is saved'}
        .
      </small>
    ) : null
  const index = job.passages.indexOf(part)
  const versions = part.readers[0].versions
  const guided = ['first', 'bpm', 'meter'].some((k) => (!index || k !== 'first') && job.options.guidance[k])
  return (
    <div className="listen-card">
      <div className="listen-top">
        <Heading start={job.offset + part.start} end={job.offset + part.end} />
        {ready.length > 1 && (
          <select aria-label="Preview passage" value={index} onChange={(e) => select(+e.target.value)}>
            {ready.map((p) => {
              const i = job.passages.indexOf(p)
              return (
                <option key={i} value={i}>
                  Passage {i + 1}
                </option>
              )
            })}
          </select>
        )}
      </div>
      <Findings part={part} guided={guided} />
      <Audition
        key={index}
        path={'ensemble/transcriptions/' + job.id + '/listen/' + index + '/' + (versions.length - 1) + '/'}
        notes={versions.at(-1)!.notes}
      />
    </div>
  )
}
