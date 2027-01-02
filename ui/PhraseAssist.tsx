import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowLeft,
  Check,
  ChevronLeft,
  ChevronRight,
  History,
  LockKeyhole,
  RefreshCw,
  ShieldCheck,
  WandSparkles,
  X,
} from 'lucide-react'
import type { EnsembleContext } from './Ensemble'
import { Revisit, Sessions } from './AstraDesk'
import { pitchName } from './EnsembleSheet'
import { Passage } from './Passage'
import { json, send } from './model'
import {
  validate,
  merge,
  operation,
  type Selection,
  type Action,
  type Focus,
  type Overlay,
  type Result,
} from './phraseChanges'
import { DraftHistory } from './ReadingPanel'

const targets: Record<Focus, string> = {
  full: 'All corrections',
  instruments: 'Instrument assignment',
  'missed notes': 'Missing notes',
  rhythm: 'Rhythm and timing',
  releases: 'Note endings',
}
const actions = {
  review: ['Fix passage', WandSparkles],
  fresh: ['Retranscribe selection', RefreshCw],
  versions: ['Compare versions', History],
  protect: ['Protect selection', LockKeyhole],
} as const

export function PassageMenu({
  pos,
  cancel,
  choose,
}: {
  pos: { x: number; y: number }
  cancel: () => void
  choose: (action: Action, focus?: Focus) => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const box = ref.current!
    box.style.left = Math.max(6, Math.min(pos.x, window.innerWidth - box.offsetWidth - 8)) + 'px'
    box.style.top = Math.max(6, Math.min(pos.y, window.innerHeight - box.offsetHeight - 8)) + 'px'
    box.querySelector('button')?.focus()
    function outside(e: PointerEvent) {
      if (!box.contains(e.target as Node)) cancel()
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [])
  return (
    <div
      ref={ref}
      className="fix-menu"
      role="menu"
      aria-label="Passage actions"
      onKeyDown={(e) => {
        const buttons = Array.from(e.currentTarget.querySelectorAll('button'))
        const i = buttons.indexOf(document.activeElement as HTMLButtonElement)
        if (e.key === 'Escape' || e.key === 'Tab') cancel()
        else if (e.key === 'ArrowDown' || e.key === 'ArrowUp')
          buttons[(i + (e.key === 'ArrowUp' ? -1 : 1) + buttons.length) % buttons.length].focus()
        else return
        e.preventDefault()
        e.stopPropagation()
      }}
    >
      <button role="menuitem" onClick={() => choose('review')}>
        <WandSparkles />
        Fix passage
      </button>
      <button role="menuitem" onClick={() => choose('review', 'instruments')}>
        Correct instruments
      </button>
      <button role="menuitem" onClick={() => choose('review', 'missed notes')}>
        Find missing notes
      </button>
      <button role="menuitem" onClick={() => choose('review', 'rhythm')}>
        Fix rhythm
      </button>
      <button role="menuitem" onClick={() => choose('review', 'releases')}>
        Check note endings
      </button>
      <hr />
      {(['fresh', 'versions', 'protect'] as const).map((k) => {
        const [name, Icon] = actions[k]
        return (
          <button role="menuitem" key={k} onClick={() => choose(k)}>
            <Icon />
            {name}
          </button>
        )
      })}
    </div>
  )
}

type Props = {
  ctx: EnsembleContext
  selection: Selection
  preview: (overlay?: Overlay) => void
  close: (message?: string) => void
}
export function PhraseAssist({ ctx, selection, preview, close }: Props) {
  const { score, fix } = ctx
  const { index, count, action } = selection
  const limit = Math.min(8, score.bars.length - index)
  const bars = score.bars.slice(index, index + count)
  const seconds = bars.at(-1)!.end - bars[0].start
  const locked = bars.filter((b) => b.protected).length
  const [focus, aim] = useState<Focus>(selection.focus ?? 'full')
  const [instruction, hint] = useState('')
  const [verify, listen] = useState(false)
  const [consent, allow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [fixed, hold] = useState(false)
  const [error, fail] = useState('')
  const [answer, show] = useState<Result | undefined>(selection.result)
  const [chosen, choose] = useState<number[]>([])
  const [after, toggle] = useState(true)
  const request = useRef<AbortController | null>(null)
  const panel = useRef<HTMLDivElement>(null)
  const first = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    first.current?.focus({ preventScroll: true })
  }, [])
  useLayoutEffect(() => {
    allow(false)
    setBusy(false)
    show(selection.result)
    choose([])
    fail('')
    return () => request.current?.abort()
  }, [score, selection])
  useLayoutEffect(() => {
    if (panel.current) panel.current.scrollTop = 0
  }, [answer])
  const groups = answer?.groups
  const comparison = useMemo(() => {
    if (!groups?.length) return
    const changes = chosen.length ? groups.filter((_, i) => chosen.includes(i)) : groups
    const next = merge(score, index, count, changes)
    const markers: Overlay['markers'] = new Map()
    for (const g of changes) {
      if (after) for (const a of g.add) markers.set(a.note.id, 'added')
      else for (const id of g.remove) markers.set(id, 'removed')
    }
    return { next, overlay: { score: after ? next : score, markers } }
  }, [score, groups, chosen, after, index, count])
  useLayoutEffect(() => {
    preview(comparison?.overlay)
    return () => preview(undefined)
  }, [comparison, preview])
  async function ask() {
    if (busy || !consent || seconds > 30 || locked === count) return
    const controller = new AbortController()
    request.current = controller
    allow(false)
    setBusy(true)
    fail('')
    const body = send({
      score: { ...score, revision: ctx.revision },
      index,
      count,
      focus,
      instruction: instruction.trim(),
      verify,
    })
    try {
      const result = await json<Result>('ensemble/phrases', {
        ...body,
        headers: { ...body.headers, 'x-scora-review': '1' },
        signal: controller.signal,
      })
      if (controller.signal.aborted) return
      validate(result, score, index, count)
      merge(score, index, count, result.groups)
      choose([])
      toggle(true)
      show(result)
    } catch (e) {
      if (!controller.signal.aborted) fail((e as Error).message)
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }
  function protect(value: boolean) {
    const next = score.bars.slice()
    bars.forEach((b, i) => {
      next[index + i] = { ...b, protected: value }
    })
    ctx.update({ ...score, bars: next })
    close(value ? 'Passage protected · Undo available' : 'Protection removed · Undo available')
  }
  function accept(all: boolean) {
    if (!groups || (!all && !chosen.length)) return
    const changes = all ? groups : groups.filter((_, i) => chosen.includes(i))
    try {
      const next = merge(score, index, count, changes)
      ctx.go(index)
      ctx.update(next)
    } catch (e) {
      fail((e as Error).message)
      return
    }
    close('Applied ' + changes.length + ' · Undo available')
  }
  const names = new Map(score.tracks.map((t) => [t.id, t.name]))
  const notes = new Map(
    bars.flatMap((b, i) => b.notes.map((note) => [note.id, { bar: index + i, note }] as const))
  )
  function line({ bar, note: n }: Result['groups'][number]['add'][number]) {
    return [
      'Bar ' + (bar + 1),
      names.get(n.track),
      pitchName(n.pitch) + (n.cents ? ' (' + n.cents + '¢)' : ''),
      'voice ' + n.voice,
      +n.start.toFixed(4) + ' + ' + +n.duration.toFixed(4),
      n.offset ? 'offset ' + +n.offset.toFixed(4) : '',
    ]
      .filter(Boolean)
      .join(' · ')
  }
  const report = !!groups?.length
  const range = count > 1 ? 'Bars ' + (index + 1) + '–' + (index + count) : 'Bar ' + (index + 1)
  const change = (k: Action) => fix?.({ index, count, action: k })
  return (
    <aside aria-label="Passage corrections" className="ens-aside fix-aside">
      <div className="fix-top">
        {action !== 'review' && score.audio && (
          <button className="icon" aria-label="Back to passage" onClick={() => change('review')}>
            <ArrowLeft />
          </button>
        )}
        <h2>{report ? 'Review changes' : actions[action][0]}</h2>
        <button
          ref={first}
          className="icon end"
          aria-label="Close passage"
          title="Close (Esc)"
          onClick={() => close()}
        >
          <X />
        </button>
      </div>
      <div ref={panel} className="ens-panel fix-panel">
        {action !== 'versions' && (
          <div className="fix-range">
            <strong>{range}</strong>
            <small>{+seconds.toFixed(2)} s</small>
            {!answer && (
              <label>
                Through bar
                <select
                  disabled={busy || fixed}
                  aria-label="Through bar"
                  value={count + index}
                  onChange={(e) => fix?.({ ...selection, count: Number(e.target.value) - index })}
                >
                  {Array.from({ length: limit }, (_, i) => (
                    <option key={i} value={index + i + 1}>
                      {index + i + 1}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
        )}
        {action === 'protect' ? (
          <>
            <p>
              Keep these bars and rests unchanged during automatic corrections. You can still edit notes by
              hand.
            </p>
            {locked < count && (
              <button className="primary" onClick={() => protect(true)}>
                <ShieldCheck />
                Protect {range.toLowerCase()}
              </button>
            )}
            {locked > 0 && (
              <>
                <small>Removing protection leaves individual note pins intact.</small>
                <button className="outlined" onClick={() => protect(false)}>
                  Remove protection
                </button>
              </>
            )}
          </>
        ) : action === 'fresh' ? (
          seconds > 24 ? (
            <small role="alert">Choose a passage of up to 24 seconds for an independent reading.</small>
          ) : (
            <Revisit key={count} ctx={ctx} count={count} onSession={hold} />
          )
        ) : action === 'versions' ? (
          <>
            <DraftHistory ctx={ctx} compareOnly />
            <Sessions ctx={ctx} history />
          </>
        ) : answer ? (
          <section className="ens-phrase" aria-label="Phrase review">
            <p role="status">{answer.summary}</p>
            {report && comparison ? (
              <>
                <div className="fix-switch">
                  <button aria-pressed={!after} onClick={() => toggle(false)}>
                    − Before
                  </button>
                  <button aria-pressed={after} onClick={() => toggle(true)}>
                    + After
                  </button>
                </div>
                <div className="fix-audition">
                  {count > 1 && (
                    <div className="fix-nav">
                      <button
                        className="icon"
                        disabled={ctx.index === index}
                        aria-label="Previous comparison bar"
                        onClick={() => ctx.go(ctx.index - 1)}
                      >
                        <ChevronLeft />
                      </button>
                      Listen · bar {ctx.index + 1}
                      <button
                        className="icon"
                        disabled={ctx.index === index + count - 1}
                        aria-label="Next comparison bar"
                        onClick={() => ctx.go(ctx.index + 1)}
                      >
                        <ChevronRight />
                      </button>
                    </div>
                  )}
                  <Passage ctx={ctx} count={1} alternative={comparison.next} label="After" compact />
                </div>
                <small>
                  {chosen.length ? 'Previewing selected edits.' : 'Previewing all edits.'} Times show start +
                  length in quarter notes.
                </small>
                {answer.groups.map((g, i) => {
                  const here = g.add[0]?.bar ?? notes.get(g.remove[0])!.bar
                  return (
                    <label className="ens-diff" key={i}>
                      <span>
                        <input
                          type="checkbox"
                          aria-label={'Select phrase edit ' + (i + 1)}
                          checked={chosen.includes(i)}
                          onChange={(e) => {
                            choose(e.target.checked ? [...chosen, i] : chosen.filter((j) => j !== i))
                            ctx.go(here)
                          }}
                        />
                        {operation(g)} · {i + 1}
                      </span>
                      {g.remove.map((id) => (
                        <del key={id}>− {line(notes.get(id)!)}</del>
                      ))}
                      {g.add.map((a) => (
                        <strong key={a.note.id}>+ {line(a)}</strong>
                      ))}
                      <small>{g.reason}</small>
                    </label>
                  )
                })}
              </>
            ) : (
              <small>No edits to apply. The score is unchanged.</small>
            )}
            <button
              className="link"
              onClick={() => {
                if (selection.result) change('review')
                else show(undefined)
              }}
            >
              Revise direction
            </button>
          </section>
        ) : busy ? (
          <div className="fix-busy">
            <p role="status">Listening to {range.toLowerCase()}…</p>
            <small>Your score stays unchanged until you accept edits.</small>
            <button
              className="outlined"
              onClick={() => {
                request.current?.abort()
                setBusy(false)
                fail('Stopped waiting. This excerpt may already have been sent.')
              }}
            >
              Cancel phrase review
            </button>
          </div>
        ) : seconds > 30 ? (
          <small role="alert">Choose a shorter passage of up to 30 seconds.</small>
        ) : locked === count ? (
          <>
            <p>
              <ShieldCheck size={16} /> Protected from automatic corrections.
            </p>
            <button className="outlined" onClick={() => change('protect')}>
              Manage protection
            </button>
          </>
        ) : (
          <>
            <label>
              What should Astra check?
              <select
                aria-label="What should Astra check?"
                value={focus}
                onChange={(e) => {
                  aim(e.target.value as Focus)
                  allow(false)
                }}
              >
                {Object.entries(targets).map(([v, name]) => (
                  <option key={v} value={v}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Musical direction (optional)
              <textarea
                rows={2}
                maxLength={500}
                placeholder="Try the oboe for the melody in this passage."
                value={instruction}
                onChange={(e) => {
                  hint(e.target.value)
                  allow(false)
                }}
              />
            </label>
            <details>
              <summary>Listening options</summary>
              <label className="ens-check">
                <input
                  type="checkbox"
                  checked={verify}
                  onChange={(e) => {
                    listen(e.target.checked)
                    allow(false)
                  }}
                />
                Check the rendered changes with a second listen
              </label>
              <small>
                If Astra suggests edits, this uses an extra turn and shares a synthesized preview and the
                proposed changes.
              </small>
            </details>
            {locked > 0 && (
              <small>
                {locked} protected {locked === 1 ? 'bar stays' : 'bars stay'} unchanged.
              </small>
            )}
            <label className="ens-check">
              <input type="checkbox" checked={consent} onChange={(e) => allow(e.target.checked)} />
              Share this passage’s audio, notation, instruments and direction
              {verify ? ', including the rendered check' : ''} with Astra using my Codex allowance.
            </label>
            <button className="primary" disabled={!consent} onClick={ask}>
              <WandSparkles />
              Review with Astra
            </button>
          </>
        )}
        {error && <small role="alert">{error}</small>}
        {!answer && !busy && action === 'review' && (
          <div className="fix-more">
            {(['fresh', 'versions', 'protect'] as const).map((k) => {
              if (k === 'protect' && locked === count) return null
              const [name, Icon] = actions[k]
              return (
                <button key={k} onClick={() => change(k)}>
                  <Icon />
                  {name}
                  <ChevronRight className="end" />
                </button>
              )
            })}
          </div>
        )}
      </div>
      {report && (
        <div className="fix-apply">
          {chosen.length > 0 && (
            <button className="primary" onClick={() => accept(false)}>
              <Check />
              Accept selected ({chosen.length})
            </button>
          )}
          <button className={chosen.length ? 'outlined' : 'primary'} onClick={() => accept(true)}>
            Accept all ({groups!.length})
          </button>
          <button className="link" onClick={() => close('No changes applied')}>
            Reject
          </button>
        </div>
      )}
    </aside>
  )
}
