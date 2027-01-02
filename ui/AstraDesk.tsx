import { useEffect, useRef, useState, type FormEvent } from 'react'
import type { EnsembleContext } from './Ensemble'
import type { EnsembleScore } from './ensembleTypes'
import { json, send, time } from './model'
import { FirstListen, type Signals } from './FirstListen'
import { Passage } from './Passage'
import { WrittenComparison } from './ReadingPanel'
import { barAt } from './passageTiming'
import { validate, merge, type Result } from './phraseChanges'
import './astra.css'

export const api = 'ensemble/transcriptions/'
const modes = {
  local: 'Local',
  quick: 'Quick',
  studio: 'Studio',
  meticulous: 'Meticulous · Experimental',
}
export type Mode = keyof typeof modes
type Remote = Exclude<Mode, 'local'>
const minutes = { quick: 10, studio: 40, meticulous: 60 }
const focus = ['full', 'rhythm', 'instruments', 'missed notes', 'releases']
const guide: Record<string, [string, string]> = {
  meter: ['Meter', '4/4'],
  bpm: ['Tempo · BPM', '120'],
  key: ['Key', 'C major'],
  tuning: ['A4 · Hz', '440'],
  first: ['First downbeat · s', '0'],
  style: ['Style', 'legato'],
  form: ['Form', 'opening section'],
}
type Version = {
  phase: string
  summary: string
  notes: number
  issues: { note?: number; at?: number; flags: string[] }[]
  meter: string
  bpm: number
  first: number
  clock: string[]
}
type Difference = {
  side: string
  staff: number
  pitch: number
  cents: number
  voice: number
  start: number
  end: number
  copies: number
}
type Reader = { calls: number; seconds: number; tokens: number | null; versions: Version[] }
type Part = {
  signals: Signals | null
  initial: { only_first: number; only_other: number; clocks: string[]; examples: Difference[] }[]
  start: number
  end: number
  done: boolean
  readers: Reader[]
  disagreements: { only_first: number; only_other: number; clocks: string[]; examples: Difference[] }[]
}
type Settings = {
  mode: Remote
  roster: string
  listeners: number
  minutes: number
  focus: string
  reference: string
  guidance: Record<string, { use: string; value: string }>
  timbre: boolean
}
export type Job = {
  test?: boolean
  id: string
  title: string
  offset: number
  message: string
  ticket: string
  state: string
  parts: string[]
  options: Settings
  per_reader: number
  maximum: number
  budget: number
  elapsed: number
  passages: Part[]
  project?: string
  revision?: number
  published?: string
  preferred: number[]
}
type Choice = { passage?: number; reader?: number; version?: number }
type Launch = (fn: () => Promise<EnsembleScore>) => Promise<void>

export function ModePicker({
  mode,
  change,
  local = true,
}: {
  mode: Mode
  change: (m: Mode) => void
  local?: boolean
}) {
  return (
    <label>
      Transcription mode
      <select aria-label="Transcription mode" value={mode} onChange={(e) => change(e.target.value as Mode)}>
        {Object.entries(modes).map(([key, name]) =>
          local || key !== 'local' ? (
            <option key={key} value={key}>
              {name}
            </option>
          ) : null
        )}
      </select>
    </label>
  )
}

function Direction({ id, name, example }: { id: string; name: string; example: string }) {
  const [use, set] = useState('auto')
  return (
    <div className="astra-line">
      <label>
        {name}
        <select
          name={'use-' + id}
          aria-label={name + ' guidance'}
          value={use}
          onChange={(e) => set(e.target.value)}
        >
          <option value="auto">Auto</option>
          <option value="hint">Hint</option>
          {id !== 'style' && id !== 'form' && <option value="lock">Lock</option>}
        </select>
      </label>
      {use !== 'auto' && (
        <label>
          Value
          <input
            required
            aria-label={name + ' value'}
            maxLength={160}
            name={'value-' + id}
            placeholder={example}
          />
        </label>
      )}
    </div>
  )
}

export function RemoteSettings({ mode, rerun = false }: { mode: Remote; rerun?: boolean }) {
  const [count, set] = useState(mode === 'meticulous' ? 2 : 1)
  const [ref, setRef] = useState('auto')
  return (
    <div className="astra">
      <p>
        {mode === 'quick'
          ? 'One independent draft and one rendered review.'
          : mode === 'studio'
            ? 'Recommended for orchestra. Review the render, check parts and releases, then reconcile.'
            : 'Independent drafts before comparison. Review disagreements before editing.'}
      </p>
      <div className="astra-line">
        {mode === 'quick' ? (
          <input type="hidden" name="listeners" value="1" />
        ) : (
          <label>
            Listeners per passage
            <select name="listeners" value={count} onChange={(e) => set(+e.target.value)}>
              {(mode === 'meticulous' ? [2, 3] : [1, 2]).map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
          </label>
        )}
        <label>
          Entire job · min
          <input
            name="minutes"
            type="number"
            min={1}
            max={480}
            required
            defaultValue={count * minutes[mode]}
          />
        </label>
        <label>
          Review focus
          <select name="focus">
            {focus.map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </label>
      </div>
      <small>
        {count} × up to {minutes[mode]} min per passage, including revision. Up to 24 s of music per passage.
        Stops early on stable readings.
      </small>
      <details>
        <summary>Guidance and advanced settings</summary>
        <small>
          Auto leaves the choice open. Hint gives context. Lock rejects conflicting readings. Times start at
          zero in this selection.
        </small>
        {!rerun && (
          <label>
            Instrument roster
            <select name="roster" defaultValue="lock">
              <option value="auto">Auto · profile parts</option>
              <option value="hint">Hint · prefer selected parts</option>
              <option value="lock">Lock · selected parts only</option>
            </select>
          </label>
        )}
        <div className="astra-grid">
          {Object.entries(guide).map(([id, [name, example]]) => (
            <Direction key={id} id={id} name={name} example={example} />
          ))}
        </div>
        {!rerun && (
          <>
            <label>
              Supplied score
              <select name="reference" value={ref} onChange={(e) => setRef(e.target.value)}>
                <option value="auto">Auto · no score</option>
                <option value="hint">Hint · share selected pitches, staff and timing</option>
                <option value="lock">Lock · keep the score here, compare only</option>
              </select>
            </label>
            {ref !== 'auto' && (
              <>
                <input
                  type="file"
                  name="supplied"
                  aria-label="Supplied Ensemble score"
                  accept=".json"
                  required
                />
                <small>
                  Ensemble v2 JSON timed to this exact selection with matching staves. Locked scores and
                  scores with pins open unchanged for comparison.
                </small>
              </>
            )}
          </>
        )}
        <label className="astra-check">
          <input type="checkbox" name="timbre" /> Include local instrument checks after drafting
        </label>
      </details>
      <small>
        Astra uses your signed-in Codex allowance. Prepare locally to inspect the exact selection and sharing
        before sending anything.
      </small>
    </div>
  )
}

export function settings(mode: Remote, data: FormData): Settings {
  const get = (k: string) => String(data.get(k) || '')
  const guidance: Settings['guidance'] = {}
  for (const id of Object.keys(guide)) {
    const use = get('use-' + id)
    if (use && use !== 'auto') guidance[id] = { use, value: get('value-' + id).trim() }
  }
  return {
    mode,
    minutes: Number(get('minutes')),
    listeners: Number(get('listeners')),
    focus: get('focus'),
    roster: get('roster') || 'lock',
    reference: get('reference') || 'auto',
    guidance,
    timbre: data.has('timbre'),
  }
}

export async function prepareAstra(mode: Remote, data: FormData, parts?: string[]) {
  const input = new FormData()
  const options = settings(mode, data)
  let supplied
  if (options.reference !== 'auto') {
    const file = data.get('supplied') as File
    if (!file?.size || file.size > 12 * 1024 ** 2) throw Error('Choose a Score JSON up to 12 MiB.')
    try {
      supplied = JSON.parse(await file.text())
    } catch {
      throw Error('Invalid Score JSON.')
    }
    if (supplied?.version !== 2) throw Error('Choose Ensemble v2 Score JSON.')
  }
  input.set('file', data.get('file') as File)
  if (data.has('test')) input.set('test', 'true')
  input.set(
    'settings',
    new Blob(
      [
        JSON.stringify({
          options,
          parts,
          title: data.get('title'),
          profile: data.get('profile'),
          start: Number(data.get('clip_start')),
          end: Number(data.get('clip_end')) || null,
          supplied,
        }),
      ],
      { type: 'application/json' }
    ),
    'options.json'
  )
  return json<Job>(api + 'prepare', { method: 'POST', body: input })
}

export function Sessions({
  ctx,
  initial,
  launch,
  close,
  history = false,
  onHistoryOpen,
  useSettings,
  scope,
}: {
  ctx?: EnsembleContext
  initial?: Job
  launch?: Launch
  close?: () => void
  history?: boolean
  onHistoryOpen?: () => void
  useSettings?: () => void
  scope?: string
}) {
  const [job, set] = useState(initial)
  const [list, items] = useState<
    { id: string; title: string; mode: Remote; test?: boolean; state: string; offset: number; end: number }[]
  >([])
  const [error, fail] = useState('')
  const [working, busy] = useState(false)
  const [consent, allow] = useState('')
  const [showAll, expand] = useState(history)
  const [preview, show] = useState<{ score: EnsembleScore; start: number; end: number; choice: Choice }>()
  const [comparing, check] = useState(false)
  const [message, explain] = useState('')
  const compareRequest = useRef<AbortController | null>(null)
  useEffect(() => () => compareRequest.current?.abort(), [ctx?.score, job?.id, preview])
  const current = useRef<AbortController | null>(null)
  const key = job?.id
  const running = working || job?.state === 'running'
  useEffect(() => () => current.current?.abort(), [])
  useEffect(() => {
    if (initial) {
      set(initial)
      show(undefined)
      allow('')
      fail('')
    }
  }, [initial])
  useEffect(() => {
    if (!showAll || job) return
    const ctrl = new AbortController()
    json<typeof list>(api.slice(0, -1) + (ctx ? '?project=' + ctx.score.id : ''), {
      signal: ctrl.signal,
      cache: 'no-store',
    })
      .then(items)
      .catch((e) => {
        if (!ctrl.signal.aborted) fail(e.message)
      })
    return () => ctrl.abort()
  }, [showAll, ctx?.score.id, key])
  useEffect(() => {
    if (!key || !running) return
    let alive = true
    const timer = setInterval(() => {
      json<Job>(api + key, { cache: 'no-store' })
        .then((j) => {
          if (alive && (j.state === 'running' || !working)) set(j)
        })
        .catch(() => {})
    }, 1400)
    return () => {
      alive = false
      clearInterval(timer)
    }
  }, [key, running, working])
  async function start(j: Job) {
    if (working || consent !== j.ticket || !j.ticket) return
    const ctrl = new AbortController()
    current.current = ctrl
    allow('')
    busy(true)
    fail('')
    show(undefined)
    const data = send({ consent: true, ticket: j.ticket })
    try {
      set(
        await json<Job>(api + j.id + '/run', {
          ...data,
          signal: ctrl.signal,
          headers: { ...data.headers, 'x-scora-listen': '1' },
        })
      )
    } catch (e) {
      if (!ctrl.signal.aborted) fail((e as Error).message)
    } finally {
      busy(false)
    }
  }
  async function stop(j: Job) {
    current.current?.abort()
    try {
      set(await json<Job>(api + j.id + '/stop', { method: 'POST' }))
    } catch (e) {
      fail((e as Error).message)
    }
  }
  async function open(j: Job, choice: Choice) {
    fail('')
    if (launch) {
      await launch(() => json<EnsembleScore>(api + j.id + '/open', send(choice)))
    } else if (ctx) {
      try {
        const score = await json<EnsembleScore>(api + j.id + '/preview', send(choice))
        const start = score.bars[0].start
        ctx.go(barAt(ctx.score, start))
        explain('')
        show({ score, start, end: score.bars.at(-1)!.end, choice })
      } catch (e) {
        fail((e as Error).message)
      }
    }
  }
  async function proposals(j: Job, choice: Choice) {
    if (!ctx?.fix || ctx.dirty || comparing || j.project !== ctx.score.id || j.revision !== ctx.revision)
      return
    const ctrl = new AbortController()
    compareRequest.current = ctrl
    check(true)
    explain('')
    try {
      const data = await json<Result & { index: number; count: number }>(api + j.id + '/proposals', {
        ...send({ project: ctx.score.id, revision: ctx.revision, choice }),
        signal: ctrl.signal,
      })
      if (ctrl.signal.aborted) return
      validate(data, ctx.score, data.index, data.count)
      merge(ctx.score, data.index, data.count, data.groups)
      if (!data.groups.length) explain(data.summary)
      else ctx.fix({ action: 'review', index: data.index, count: data.count, result: data })
    } catch (e) {
      if (!ctrl.signal.aborted) explain((e as Error).message)
    } finally {
      check(false)
    }
  }
  const action = launch ? 'Open' : 'Compare'
  if (!job)
    return (
      <div className="astra">
        <button type="button" className="link" aria-expanded={showAll} onClick={() => expand(!showAll)}>
          Saved Astra sessions
        </button>
        {showAll &&
          (!list.length ? (
            <small>No saved sessions here.</small>
          ) : (
            list.map((r) => (
              <button
                key={r.id}
                type="button"
                className="ens-cue"
                onClick={() =>
                  json<Job>(api + r.id, { cache: 'no-store' })
                    .then((j) => {
                      set(j)
                      onHistoryOpen?.()
                    })
                    .catch((e) => fail(e.message))
                }
              >
                {r.test && 'Settings test · '}
                {r.title} · {modes[r.mode]} · {r.offset.toFixed(2)}–{r.end.toFixed(2)} s · {r.state}
              </button>
            ))
          ))}
        {error && <small role="alert">{error}</small>}
      </div>
    )
  const o = job.options
  const last = job.passages.at(-1)!
  const canRun = ['ready', 'paused'].includes(job.state) && !running
  const available = job.passages.every((p) => p.readers[0].versions.length > 0)
  const bar = ctx?.score.bars[ctx.index]
  const settingsSummary = (
    <>
      <small>
        Source {job.offset.toFixed(3)}–{(last.end + job.offset).toFixed(3)} s · {job.passages.length}{' '}
        {job.passages.length === 1 ? 'passage' : 'passages'} · {o.listeners}{' '}
        {o.listeners === 1 ? 'listener' : 'listeners'} · up to {job.per_reader} min per listener per passage
      </small>
      <small>
        {o.focus} · roster {o.roster} · {job.parts.join(', ')}
      </small>
      {!!job.preferred.length && (
        <small>Preferred · {job.preferred.map((i) => job.parts[i]).join(', ')}</small>
      )}
      {Object.entries(o.guidance).map(([k, g]) => (
        <small key={k}>
          {guide[k]?.[0] ?? k} · {g.use} · {g.value}
        </small>
      ))}
      <small>
        Supplied score · {o.reference === 'auto' ? 'none' : o.reference} · instrument check{' '}
        {o.timbre ? 'on' : 'off'}
      </small>
    </>
  )
  return (
    <div className="astra astra-job" aria-label="Listening session">
      <div className="listen-top">
        <strong>
          {job.test && 'Settings test · '}
          {modes[o.mode]} · {job.title}
        </strong>
        <small>
          {job.elapsed > 0 && time(Math.floor(job.elapsed)) + ' elapsed · '}
          {job.budget} min limit
        </small>
      </div>
      {(canRun || !launch) && settingsSummary}
      <span role="status">{working && job.state !== 'running' ? 'Starting Astra…' : job.message}</span>
      {launch && <FirstListen key={job.id} job={job} running={running} />}
      {canRun && (
        <>
          <small>
            Send only the listed mono excerpts, instrument types and guidance
            {o.reference === 'hint' ? ', supplied pitches, staff and times' : ''} to signed-in Codex Astra.
            Reviews also send draft notes, renders and local flags. Independent readings are shared only for
            reconciliation. This uses AI allowance and may finish early. Do not proceed if your account
            permits paid overages.
          </small>
          <label className="astra-check">
            <input
              type="checkbox"
              checked={!!consent && consent === job.ticket}
              onChange={(e) => allow(e.target.checked ? job.ticket : '')}
            />{' '}
            I authorize this material and included AI usage for this run.
          </label>
          <button
            type="button"
            className="primary"
            disabled={!consent || consent !== job.ticket}
            onClick={() => void start(job)}
          >
            {job.state === 'paused' ? 'Resume Astra' : 'Start Astra'}
          </button>
        </>
      )}
      {running && (
        <button type="button" className="outlined" onClick={() => void stop(job)}>
          {launch ? 'Stop transcription' : 'Stop listening'}
        </button>
      )}
      {error && <small role="alert">{error}</small>}
      {available && !running && (
        <div className="astra-line">
          {useSettings && (
            <button type="button" className="primary" onClick={useSettings}>
              Prepare {scope}
            </button>
          )}
          <button type="button" className="outlined" onClick={() => void open(job, {})}>
            {action} {job.test ? 'test draft' : 'latest draft'}
          </button>
        </div>
      )}
      {available && !running && useSettings && (
        <small>The next run starts fresh with your original settings and requires separate approval.</small>
      )}
      {preview && ctx && bar && bar.end > preview.start && bar.start < preview.end && (
        <>
          {job.project && ctx.fix && !ctx.dirty && job.revision === ctx.revision ? (
            <button
              type="button"
              className="primary"
              disabled={comparing}
              onClick={() => void proposals(job, preview.choice)}
            >
              Review changes
            </button>
          ) : (
            <small>Comparison only. Edits require an independent reading of the current saved version.</small>
          )}
          {message && <small role="status">{message}</small>}
          {preview.end - preview.start > 12 && (
            <small>Listen in sections up to 12 seconds. Move to the next bar for the rest.</small>
          )}
          <Passage
            ctx={ctx}
            count={job.project ? 8 : 1}
            bounds={preview}
            alternative={preview.score}
            label="Astra"
          />
          <WrittenComparison ctx={ctx} alternative={preview.score} />
        </>
      )}
      <details className="astra-info">
        <summary>Passage details{!canRun && launch && ' and settings'}</summary>
        {!canRun && launch && settingsSummary}
        {job.passages.map((part, i) => (
          <details key={i}>
            <summary>
              Passage {i + 1} · {(job.offset + part.start).toFixed(2)}–{(job.offset + part.end).toFixed(2)} s
              · {part.done ? 'reviewed' : part.readers[0].versions.length ? 'draft saved' : 'pending'}
            </summary>
            {[part.initial ?? [], part.disagreements].map((group, stage) =>
              group.map((d, k) => (
                <details key={stage + '-' + k}>
                  <summary>
                    {stage === 0 ? 'Independent drafts' : 'Before reconciliation'} · first only {d.only_first}
                    , reader {k + 2} only {d.only_other}
                  </summary>
                  <small>Clock differences · {d.clocks.join(', ') || 'none'}. Up to 12 examples each.</small>
                  {d.examples.map((e, i) => (
                    <small key={i}>
                      Reader {e.side === 'first' ? 1 : k + 2} · {job.parts[e.staff]} · voice {e.voice} · MIDI{' '}
                      {e.pitch} {e.cents !== 0 && e.cents + ' cents'} · {e.start.toFixed(3)}–
                      {e.end.toFixed(3)} s × {e.copies}
                    </small>
                  ))}
                </details>
              ))
            )}
            {part.readers.map((r, k) => (
              <div className="astra" key={k}>
                <strong>
                  Listener {k + 1} · {r.calls} turns · {Math.ceil(r.seconds)} s
                </strong>
                <small>{r.tokens == null ? 'Token usage unavailable' : r.tokens + ' reported tokens'}</small>
                {r.versions.map((v, n) => (
                  <div className="astra-version" key={n}>
                    <strong>
                      {v.phase} · {v.notes} notes · {v.meter} · ♩ {v.bpm}
                    </strong>
                    <small>
                      Downbeat +{v.first} s · {v.summary}
                    </small>
                    {v.clock.map((flag) => (
                      <small key={flag}>{flag}</small>
                    ))}
                    {v.issues.length > 0 && (
                      <details>
                        <summary>{v.issues.length} flags</summary>
                        {v.issues.map((x, k) => (
                          <small key={k}>
                            {x.at != null ? '+' + x.at.toFixed(3) + ' s · ' : ''}
                            {x.flags.join(', ')}
                          </small>
                        ))}
                      </details>
                    )}
                    <button
                      type="button"
                      disabled={running}
                      className="link"
                      onClick={() => void open(job, { passage: i, reader: k, version: n })}
                    >
                      {action} this passage
                    </button>
                  </div>
                ))}
              </div>
            ))}
          </details>
        ))}
        {launch && (
          <small>
            Opening a draft makes a separate local project. With a locked or pinned reference, open the
            preserved score and compare readings in Assist.
          </small>
        )}
      </details>
      {!running && (
        <button
          type="button"
          className="link"
          onClick={() => {
            set(undefined)
            allow('')
            show(undefined)
            close?.()
          }}
        >
          {useSettings ? 'Back to settings' : 'Close session'}
        </button>
      )}
    </div>
  )
}

export function Revisit({
  ctx,
  count,
  onSession,
}: {
  ctx: EnsembleContext
  count?: number
  onSession?: (active: boolean) => void
}) {
  const [mode, change] = useState<Mode>('quick')
  const [job, set] = useState<Job>()
  const [error, fail] = useState('')
  const [pending, busy] = useState(false)
  useEffect(() => {
    onSession?.(pending || !!job)
  }, [pending, job, onSession])
  async function prepare(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (mode === 'local') return
    busy(true)
    fail('')
    const data = new FormData(e.currentTarget)
    try {
      const j = await json<Job>(
        api + 'passage',
        send({
          project: ctx.score.id,
          revision: ctx.revision,
          index: ctx.passage?.index ?? ctx.index,
          count: Number(data.get('count')),
          options: settings(mode, data),
        })
      )
      set(j)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      busy(false)
    }
  }
  return (
    <div className="astra">
      {(!count || !job) && (
        <details open={count ? true : undefined}>
          <summary>Independent Astra reading</summary>
          <form onSubmit={prepare} className="astra" key={ctx.passage?.index ?? ctx.index}>
            <small>
              Astra hears the selected recording without your notes. Compare the new draft before deciding
              what to keep.
            </small>
            {count ? (
              <input name="count" type="hidden" value={count} />
            ) : (
              <label>
                Recording passage
                <select name="count">
                  {ctx.score.bars.slice(ctx.index, ctx.index + 8).map((b, k) => {
                    const seconds = b.end - ctx.score.bars[ctx.index].start
                    return (
                      <option key={k} value={k + 1} disabled={seconds > 24}>
                        {k ? 'Bars ' + (ctx.index + 1) + '–' + (ctx.index + k + 1) : 'Bar ' + (ctx.index + 1)}{' '}
                        · {seconds.toFixed(1)} s
                      </option>
                    )
                  })}
                </select>
              </label>
            )}
            <ModePicker mode={mode} change={change} local={false} />
            {mode !== 'local' &&
              (count ? (
                <details>
                  <summary>Time, focus and listening options</summary>
                  <RemoteSettings key={mode} mode={mode} rerun />
                </details>
              ) : (
                <RemoteSettings key={mode} mode={mode} rerun />
              ))}
            <button className="outlined" disabled={ctx.dirty || pending || !!job}>
              Prepare passage
            </button>
            {ctx.dirty && <small>Save edits first to match the recording boundaries.</small>}
            {error && <small role="alert">{error}</small>}
          </form>
        </details>
      )}
      {(!count || job) && <Sessions ctx={ctx} initial={job} close={() => set(undefined)} />}
    </div>
  )
}

export function VerifiedBar({ ctx }: { ctx: EnsembleContext }) {
  const [marks, set] = useState<{ revision: number; bars: number[] }>()
  const url = api + 'verified/' + ctx.score.id
  useEffect(() => {
    const ctrl = new AbortController()
    json<typeof marks>(url, { signal: ctrl.signal, cache: 'no-store' })
      .then(set)
      .catch(() => {})
    return () => ctrl.abort()
  }, [url, ctx.revision])
  const yes = !ctx.dirty && marks && marks.revision === ctx.revision && marks.bars.includes(ctx.index)
  return (
    <label className="astra-check">
      <input
        type="checkbox"
        checked={!!yes}
        disabled={ctx.dirty}
        onChange={(e) => {
          void json<typeof marks>(
            url,
            send({ revision: ctx.revision, bar: ctx.index, verified: e.target.checked })
          )
            .then(set)
            .catch((e) => ctx.warn(e.message))
        }}
      />{' '}
      {ctx.dirty ? 'Save to verify this bar' : 'Musician verified · saved version'}
    </label>
  )
}
