import { useRef, useState } from 'react'
import { ArrowLeftRight, ChevronDown, ChevronRight, LockKeyhole, LockKeyholeOpen } from 'lucide-react'
import { colors, displayPitch, json, names, send, type Bar, type Note } from './model'
import './assignment.css'

const percent = (n: number) => Math.floor(n * 100 + 1e-9) + '%'
const estimated = (n: Note) => n.p !== 'R' && !n.locked && n.confidence != null

// Weight by written duration so that a string of short notes doesn't dominate a held tone.
function voiceConfidence(part: Note[]) {
  const scored = part.filter(estimated)
  const length = scored.reduce((sum, n) => sum + n.d, 0)
  return length ? percent(scored.reduce((sum, n) => sum + n.d * n.confidence!, 0) / length) : ''
}

export function Assignment({ bar, change }: { bar: Bar; change: (bar: Bar) => void }) {
  const [expanded, expand] = useState(false)
  const [choice, select] = useState<[number, number]>()
  const [busy, setBusy] = useState(false)
  const [error, warn] = useState('')
  const current = useRef(bar)
  current.current = bar
  const uncertain = bar.parts.flatMap((part, v) =>
    part.flatMap((n, i) => (estimated(n) && n.confidence! < 0.65 ? [{ v, i, c: n.confidence! }] : []))
  )
  const weakest = uncertain.sort((a, b) => a.c - b.c)[0]
  const [source, index] = choice ?? (weakest ? [weakest.v, weakest.i] : [1, 0])
  const note = bar.parts[source]?.[index]
  const onset = bar.parts[source].slice(0, index).reduce((sum, n) => sum + n.d, 0)
  const valid = note && note.p !== 'R' && !busy
  const level = (n: Note) => (n.locked ? 'Pinned' : estimated(n) ? percent(n.confidence!) : 'No estimate')
  function pin() {
    const next = structuredClone(bar)
    next.parts[source][index].locked = !note.locked
    select([source, index])
    warn('')
    change(next)
  }
  async function swap(target: number) {
    if (!valid || source === target) return
    setBusy(true)
    warn('')
    try {
      const next = await json<Bar>('reassign', send({ bar, source, index, target }))
      if (bar !== current.current) {
        warn('The draft changed. Reselect the note and try again.')
        return
      }
      let t = 0
      const moved = next.parts[target].findIndex((n) => (t += n.d) > onset)
      select([target, moved])
      change(next)
    } catch (e) {
      warn((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="assign">
      <button
        type="button"
        className="assign-heading"
        aria-label="Staff assignment"
        aria-expanded={expanded}
        onClick={() => expand(!expanded)}
      >
        <ArrowLeftRight size={15} /> Staff assignment
        {uncertain.length > 0 && <small>{uncertain.length} below 65%</small>}
        {expanded ? <ChevronDown className="end" size={16} /> : <ChevronRight className="end" size={16} />}
      </button>
      {expanded && (
        <div
          className="assign-body"
          onKeyDown={(e) => {
            if (e.metaKey || e.ctrlKey || e.altKey || e.repeat || !/^[1-4]$/.test(e.key)) return
            e.preventDefault()
            void swap(Number(e.key) - 1)
          }}
        >
          <p>
            Select a note, then choose a staff or press 1–4 to swap its time span. Both sides are pinned for
            future passes.
          </p>
          <div className="assign-lanes">
            {bar.parts.map((part, v) => (
              <div className="assign-lane" key={v}>
                <span style={{ color: colors[v] }} title="Average confidence weighted by duration">
                  {names[v]}
                  <small>{voiceConfidence(part)}</small>
                </span>
                {part.map((n, i) => (
                  <button
                    type="button"
                    key={i}
                    className={estimated(n) && n.confidence! < 0.65 ? 'uncertain' : ''}
                    style={{ flexGrow: n.d }}
                    title={names[v] + ' · ' + displayPitch(n.p) + ' · ' + level(n)}
                    aria-label={'Select ' + names[v] + ' note ' + (i + 1)}
                    aria-pressed={v === source && index === i}
                    disabled={busy || (n.p === 'R' && !n.locked)}
                    onClick={(e) => {
                      // WebKit doesn't focus buttons on pointer activation by default.
                      e.currentTarget.focus()
                      select([v, i])
                      warn('')
                    }}
                  >
                    {n.p === 'R' ? '–' : displayPitch(n.p)}
                    {n.locked ? (
                      <LockKeyhole size={11} aria-label="Pinned" />
                    ) : (
                      estimated(n) && <small>{level(n)}</small>
                    )}
                  </button>
                ))}
              </div>
            ))}
          </div>
          <div className="assign-targets">
            {names.map((name, v) => (
              <button
                type="button"
                key={name}
                className="outlined"
                aria-label={'Swap with ' + name}
                disabled={!valid || source === v}
                onClick={() => swap(v)}
              >
                <kbd>{v + 1}</kbd>
                {name}
              </button>
            ))}
            <button
              type="button"
              className="outlined end"
              onClick={pin}
              disabled={!note || busy}
              title="Pinned notes survive local reanalysis"
              aria-label={note?.locked ? 'Unpin note' : 'Pin note'}
            >
              {note?.locked ? <LockKeyholeOpen /> : <LockKeyhole />} {note?.locked ? 'Unpin' : 'Pin'}
            </button>
          </div>
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          <small role="status">
            {busy
              ? 'Swapping notes…'
              : note
                ? names[source] + ' · ' + displayPitch(note.p) + ' · ' + level(note)
                : 'Select a note'}
          </small>
          <p>
            Amber marks estimates below 65%. Staff percentages average unpinned notes by duration. Select
            Apply changes to save.
          </p>
        </div>
      )}
    </section>
  )
}
