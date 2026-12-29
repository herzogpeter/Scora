import { useEffect, useRef, useState } from 'react'
import { ChevronDown, ChevronRight, LoaderCircle, Sparkles } from 'lucide-react'
import { Reference } from './Inspector'
import {
  beat,
  displayPitch,
  json,
  names,
  send,
  type Bar,
  type Note,
  type Project,
  type Report,
} from './model'
import './ultra.css'

type Availability = { available: boolean; audio: boolean; message: string }
type Replacement = { pitch: string; duration: number; shift: number; tie: boolean }
type Edit = { duration: number; lines: { part: number; notes: Replacement[] }[] }
type Suggestion = {
  edit?: Edit | null
  bar?: number
  rule: string
  tick: number
  advice: string
  figure: string | null
  part: number | null
  pitch: string | null
}
type Review = { summary: string; suggestions: Suggestion[] }
type Props = {
  open: boolean
  revision: number
  report: Report
  index: number
  lengths: number[]
  draft: () => Project | undefined
  stage: (bar: Bar, i: number) => void
  setStaging: (v: boolean) => void
  typed: WeakSet<Note>
}

// Returned pitch proposals refer to exact onsets in the submitted bar.
function onset(bar: Bar, part: number, tick: number) {
  let position = 0
  for (const note of bar.parts[part] ?? []) {
    if (position === tick) return note
    position += note.d
  }
}

function describeEdit(bar: Bar, tick: number, edit: Edit) {
  const actions = new Set<string>()
  const format = (n: Replacement) => {
    const shift = n.shift ? ' (' + (n.shift > 0 ? '+' : '') + Number(n.shift.toFixed(3)) + ')' : ''
    return displayPitch(n.pitch) + ' × ' + n.duration + shift + (n.tie ? ' ~' : '')
  }
  let pinned = false
  const lines = edit.lines.map(({ part, notes }) => {
    let t = 0
    const old: Replacement[] = []
    let pos = tick
    const replacements = new Map<number, Replacement>()
    for (const note of notes) {
      replacements.set(pos, note)
      pos += note.duration
    }
    for (const n of bar.parts[part]) {
      if (t < tick + edit.duration && t + n.d > tick) {
        const replacement = replacements.get(t)
        if (
          n.locked &&
          (!replacement ||
            replacement.duration !== n.d ||
            replacement.pitch !== n.p ||
            replacement.tie !== !!n.tie ||
            replacement.shift !== (n.shift ?? 0))
        )
          pinned = true
        old.push({ pitch: n.p, duration: n.d, shift: n.shift ?? 0, tie: !!n.tie })
      }
      t += n.d
    }
    if (notes.length > old.length) actions.add('Split')
    if (notes.length < old.length) actions.add('Join')
    if (old.every((n) => n.pitch === 'R') && notes.some((n) => n.pitch !== 'R')) actions.add('Insert')
    if (notes.every((n) => n.pitch === 'R') && old.some((n) => n.pitch !== 'R')) actions.add('Rest')
    if (
      notes.some((n, i) => n.shift !== (old[i]?.shift ?? 0)) ||
      (notes.length === old.length && notes.some((n, i) => n.duration !== old[i].duration))
    )
      actions.add('Timing')
    if (notes.some((n, i) => n.tie && !old[i]?.tie)) actions.add('Tie')
    if (old.some((n, i) => n.tie && !notes[i]?.tie)) actions.add('Untie')
    return { name: names[part], before: old.map(format).join(' · '), after: notes.map(format).join(' · ') }
  })
  if (lines.length === 2) actions.add('Move between staves')
  return { pinned, lines, title: [...actions].join(' · ') || 'Replace' }
}

export function UltraReview(props: Props) {
  const [expanded, expand] = useState(props.open)
  const [status, setStatus] = useState<Availability>()
  useEffect(() => {
    if (!expanded || status) return
    const controller = new AbortController()
    json<Availability>('ultra/status', { signal: controller.signal })
      .then((value) => {
        if (!controller.signal.aborted) setStatus(value)
      })
      .catch((error) => {
        if (!controller.signal.aborted) setStatus({ available: false, audio: false, message: error.message })
      })
    return () => controller.abort()
  }, [expanded, status])

  return (
    <section className="ultra">
      <button className="ultra-heading" aria-expanded={expanded} onClick={() => expand(!expanded)}>
        <Sparkles size={15} /> GPT-6.3 Astra · Ultra
        {expanded ? <ChevronDown className="end" size={16} /> : <ChevronRight className="end" size={16} />}
      </button>
      <div hidden={!expanded} className="ultra-body">
        {!status ? (
          <small role="status">Checking Codex access…</small>
        ) : !status.available ? (
          <div className="ultra-row">
            <p role="status">{status.message}</p>
            <button className="outlined end" onClick={() => setStatus(undefined)}>
              Check again
            </button>
          </div>
        ) : (
          <ReviewRequest key={props.revision} {...props} expanded={expanded} audioSupported={status.audio} />
        )}
      </div>
    </section>
  )
}

// Manual draft changes remount this component, cancelling the old request. Staging a
// proposal preserves the rest of the response for comparison with the original draft.
function ReviewRequest({
  index,
  draft,
  stage,
  setStaging,
  typed,
  report,
  audioSupported,
  expanded,
  lengths,
}: Props & { audioSupported: boolean; expanded: boolean }) {
  const [last, chooseLast] = useState(index)
  const clipSeconds = lengths[last - index]
  const span = last === index ? 'bar ' + (index + 1) : 'bars ' + (index + 1) + '–' + (last + 1)
  const controller = useRef<AbortController | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, warn] = useState('')
  const [audio, setAudio] = useState(false)
  const [response, setResponse] = useState<{
    review: Review
    project: Project
    submitted: Project
    includedAudio: boolean
  }>()
  const [staged, setStaged] = useState<Set<number>>(new Set())
  const [updating, setUpdating] = useState(false)
  const canInclude = audioSupported && clipSeconds > 0 && clipSeconds <= 30
  useEffect(
    () => () => {
      controller.current?.abort()
      setStaging(false)
    },
    [setStaging]
  )
  useEffect(() => {
    if (!expanded) cancel()
  }, [expanded])

  async function run() {
    const project = draft()
    if (!project || controller.current) return
    const request = new AbortController()
    controller.current = request
    setBusy(true)
    warn('')
    const includedAudio = audio && canInclude
    // Review a snapshot. Never clear a lock in the actual draft.
    const submitted = { ...project, bars: project.bars.slice() }
    const b = project.bars[index]
    submitted.bars[index] = {
      ...b,
      parts: b.parts.map((line) => line.map((n) => (typed.has(n) ? { ...n, locked: false } : n))),
    }
    const options = send({ project: submitted, index, last, audio: includedAudio })
    try {
      const review = await json<Review>('ultra/review', {
        ...options,
        headers: { ...options.headers, 'X-Scora-Review': '1' },
        signal: request.signal,
      })
      if (!request.signal.aborted) {
        setResponse({ review, project, submitted, includedAudio })
        setStaged(new Set())
      }
    } catch (err) {
      if (!request.signal.aborted) warn((err as Error).message)
    } finally {
      if (controller.current === request && !request.signal.aborted) {
        controller.current = null
        setBusy(false)
      }
    }
  }
  function cancel() {
    controller.current?.abort()
    controller.current = null
    setBusy(false)
    setUpdating(false)
    setStaging(false)
  }
  // Rebuild from the submitted draft on every toggle so removing an edit
  // never changes the meaning of another suggestion’s original onset.
  const actionable =
    response?.review.suggestions.flatMap((s, i) => (s.figure || s.pitch || s.edit ? [i] : [])) ?? []
  async function toggle(i: number | 'all' | 'none') {
    if (!response || controller.current) return
    const { project, submitted, review, includedAudio } = response
    const next = new Set(staged)
    if (i === 'all') actionable.forEach((k) => next.add(k))
    else if (i === 'none') next.clear()
    else if (next.has(i)) next.delete(i)
    else next.add(i)
    const barOf = (k: number) => (review.suggestions[k].bar ?? index + 1) - 1
    const selected = [...next].sort((a, b) => a - b)
    const changed = new Set(selected.map(barOf))
    const touched = new Set([...changed, ...[...staged].map(barOf)])
    const request = new AbortController()
    controller.current = request
    warn('')
    setUpdating(true)
    setStaging(true)
    try {
      let result = project
      if (selected.length) {
        result = await json<Project>('ultra/stage', {
          ...send({ payload: { project: submitted, index, last, audio: includedAudio }, review, selected }),
          signal: request.signal,
        })
      }
      if (request.signal.aborted) return
      if (changed.has(index)) {
        // Restore manual provenance on untouched notes even if a splitting
        // edit changed the indices of notes further along this staff.
        result.bars[index].parts.forEach((line, v) => {
          let tick = 0
          for (const n of line) {
            const before = onset(project.bars[index], v, tick)
            if (before && typed.has(before) && !n.ai_edited) {
              n.locked = true
              typed.add(n)
            }
            tick += n.d
          }
        })
      }
      for (const at of touched) stage(changed.has(at) ? result.bars[at] : project.bars[at], at)
      setStaged(next)
    } catch (e) {
      if (!request.signal.aborted) warn((e as Error).message)
    } finally {
      if (controller.current === request) cancel()
    }
  }
  return (
    <>
      <p>
        Review uses your ChatGPT allowance through Codex. Scora sends {span}, one neighboring bar on each side
        and local checks, including aggregate patterns from similar bars. Optional audio covers only the
        selected bars. The title and video URL stay local.
      </p>
      <div className="ultra-row">
        <label>
          Through bar
          <select
            aria-label="Review through bar"
            value={last}
            disabled={busy || updating}
            onChange={(e) => {
              chooseLast(+e.target.value)
              setResponse(undefined)
              warn('')
              setAudio(false)
            }}
          >
            {lengths.map((_, k) => (
              <option key={k} value={index + k}>
                {index + k + 1}
              </option>
            ))}
          </select>
        </label>
        <label className="check">
          <input
            type="checkbox"
            aria-label="Include bar audio"
            checked={audio && canInclude}
            disabled={busy || updating || !canInclude}
            onChange={(e) => setAudio(e.target.checked)}
          />
          Include bar audio
          <small>
            {!audioSupported
              ? 'Unavailable in this Codex version'
              : canInclude
                ? span + ' · ' + clipSeconds.toFixed(1) + ' s'
                : 'Requires a clip of 30 s or less'}
          </small>
        </label>
        {busy ? (
          <button className="outlined end" onClick={cancel}>
            <LoaderCircle className="spin" />
            Cancel review
          </button>
        ) : (
          <button className="primary end" disabled={updating} onClick={run}>
            {response ? 'Review again' : last === index ? 'Review bar' : 'Review bars'}
          </button>
        )}
      </div>
      {updating && <small role="status">Validating the selected changes locally…</small>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {response && !busy && (
        <div className="ultra-results">
          <div role="status">
            <strong>{response.includedAudio ? 'Notation and audio' : 'Notation only'}</strong>
            <p>{response.review.summary}</p>
            {actionable.length > 1 && (
              <div className="ultra-row">
                <button
                  className="outlined"
                  disabled={updating || staged.size === actionable.length}
                  onClick={() => toggle('all')}
                >
                  Stage all
                </button>
                <button
                  className="outlined"
                  disabled={updating || !staged.size}
                  onClick={() => toggle('none')}
                >
                  Unstage all
                </button>
                <small>Stage linked changes together to preserve ties.</small>
              </div>
            )}
          </div>
          {response.review.suggestions.map((s, i) => {
            const rule = report.rules[s.rule]
            if (!rule) return null
            const original = response.submitted.bars[(s.bar ?? index + 1) - 1]
            const pitched = s.part !== null && s.pitch
            const note = pitched ? onset(original, s.part!, s.tick) : undefined
            const prior = pitched ? note?.p : original.figures[s.tick]
            const diff = s.edit ? describeEdit(original, s.tick, s.edit) : null
            const pinned = diff?.pinned || !!note?.locked
            const label = diff ? 'edit' : pitched ? 'pitch' : 'figure'
            const next = s.figure || s.pitch
            const done = staged.has(i)
            return (
              <article key={i} className={done ? 'ai-staged' : undefined}>
                <div className="ultra-row">
                  <strong>
                    Bar {s.bar ?? index + 1} · beat {beat(s.tick, response.project)} ·{' '}
                    {diff?.title ?? (pitched ? names[s.part!] : rule.category)}
                  </strong>
                  {next && (
                    <span className="ultra-change">
                      {prior ? displayPitch(prior) : '—'} → {displayPitch(next)}
                    </span>
                  )}
                  {(diff || next) && (
                    <button className="outlined end" disabled={updating || pinned} onClick={() => toggle(i)}>
                      {pinned ? 'Pinned' : (done ? 'Unstage ' : 'Stage ') + label}
                    </button>
                  )}
                </div>
                {diff && (
                  <div className="structural-change">
                    {diff.lines.map((line) => (
                      <div key={line.name}>
                        <strong>{line.name}</strong>
                        <span>Draft</span>
                        <code>{line.before}</code>
                        <span>AI</span>
                        <code>{line.after}</code>
                      </div>
                    ))}
                    <small>Pitch × sixteenths · (± onset shift in sixteenths) · ~ tie to next</small>
                  </div>
                )}
                <p>{s.advice}</p>
                <Reference rule={rule} />
              </article>
            )
          })}
          {staged.size > 0 && (
            <small role="status">
              {staged.size} staged in this draft. Apply changes saves and rechecks the score. Undo restores
              the whole edit.
            </small>
          )}
        </div>
      )}
    </>
  )
}
