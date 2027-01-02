import { useMemo, useState } from 'react'
import type { EnsembleContext } from './Ensemble'
import { pitchName } from './EnsembleSheet'
import type { Chain } from './ensembleTies'
import { VerifiedBar } from './AstraDesk'
import { Passage } from './Passage'
import { priorities, durationMs, tiedDurationMs } from './draftCues'

export function DraftDesk({
  ctx,
  ties,
  rhythm,
  closer,
}: {
  ctx: EnsembleContext
  ties: Map<string, Chain>
  rhythm: () => void
  closer: () => void
}) {
  const { score, index, note, go, select } = ctx
  const queue = useMemo(() => priorities(score, ties), [score.tracks, score.bars, ties])
  const names = new Map(score.tracks.map((t) => [t.id, t.name]))
  const [limit, more] = useState(5)
  const bar = score.bars[index]
  const here = queue.find((e) => e.index === index)
  const shown = note ?? here?.cues[0]?.note
  const chain = shown && ties.get(shown.id)
  const position = here?.cues.findIndex((e) => e.note.id === shown?.id) ?? -1
  const reasons = here?.cues[position]?.reasons
  const selectedIndex = note ? position : -1
  const next = !queue.length
    ? undefined
    : here && selectedIndex + 1 < here.cues.length
      ? { index, cues: [here.cues[selectedIndex + 1]] }
      : queue[(queue.findIndex((e) => e.index === index) + 1) % queue.length]
  return (
    <section className="ens-reading" aria-label="Draft listening">
      <h2>Listen · bar {index + 1}</h2>
      <Passage ctx={ctx} count={1} />
      <VerifiedBar ctx={ctx} />
      {shown && (
        <small>
          {names.get(shown.track)} · {pitchName(shown.pitch)} ·{' '}
          {chain && chain.length > 1
            ? tiedDurationMs(score.bars, chain) + ' ms across tie'
            : durationMs(bar, shown) + ' ms'}
          {shown.confidence != null && ' · ' + Math.round(100 * shown.confidence) + '% estimate'}
          {reasons && (
            <>
              <br />
              {reasons.join(' · ')}
            </>
          )}
        </small>
      )}
      <div className="ens-stack">
        {next && next.cues[0].note.id !== note?.id && (
          <button
            type="button"
            className="link"
            onClick={() => {
              go(next.index)
              select(next.cues[0].note.track, next.cues[0].note.id)
            }}
          >
            Next flag
          </button>
        )}
        <button type="button" className="link" onClick={rhythm}>
          Check pulse
        </button>
        <button type="button" className="link end" onClick={closer}>
          Review locally
        </button>
      </div>
      <details>
        <summary>Passages to check · {queue.length} bars</summary>
        <div className="ens-reading">
          <small>
            Most flagged notes first. Choose a bar to edit its first flag. Pin a correction to clear that
            note.
          </small>
          {!queue.length && (
            <small>No flags on unpinned notes. Missing notes can still need attention.</small>
          )}
          {queue.slice(0, limit).map(({ index: i, cues }) => {
            const { note: n, reasons } = cues[0]
            const quarters = ties.get(n.id)?.reduce((sum, p) => sum + p.note.duration, 0) ?? n.duration
            return (
              <button
                type="button"
                className="ens-cue"
                key={i}
                aria-pressed={index === i}
                onClick={() => {
                  go(i)
                  select(n.track, n.id)
                }}
              >
                <strong>
                  Bar {i + 1} · {cues.length} to check
                </strong>
                <small>
                  {names.get(n.track)} · {pitchName(n.pitch)} · {+quarters.toFixed(3)} ♩<br />
                  {reasons.join(' · ')}
                </small>
              </button>
            )
          })}
          {limit < queue.length && (
            <button className="link" onClick={() => more(limit + 10)}>
              More passages
            </button>
          )}
        </div>
      </details>
    </section>
  )
}
