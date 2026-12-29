import { useState } from 'react'
import { ChevronRight, ChevronDown, Music2 } from 'lucide-react'
import {
  beat,
  displayPitch,
  names,
  ornaments,
  ticks,
  tripletShift,
  type Bar,
  type Project,
  type Clue,
  type Note,
} from './model'
import './expression.css'

type Props = {
  p: Project
  bar: Bar
  index: number
  clues: Clue[]
  change: (b: Bar) => void
  style: Project['ornament_style']
  custom: [number, number]
  configure: (v: [number, number]) => void
  setStyle: (v: Project['ornament_style']) => void
}
function restPieces(duration: number) {
  const pieces: number[] = []
  for (const d of [16, 12, 8, 6, 4, 3, 2, 1]) {
    if (duration >= d) {
      duration -= d
      pieces.push(d)
    }
  }
  return pieces
}
export function Expression({ p, bar, index, clues, change, style, setStyle, custom, configure }: Props) {
  const [open, toggle] = useState(false)
  const [v, choose] = useState(0)
  const [j, pick] = useState(0)
  const part = bar.parts[v]
  const n = part[j]
  const next = part[j + 1] ?? p.bars[index + 1]?.parts[v][0]
  const canTie = n && n.p !== 'R' && n.p === next?.p
  const group = part.slice(j, j + 3)
  const canGroup =
    n?.d === 4 ||
    (group.length === 3 && group.every((q) => !q.triplet) && group.reduce((s, q) => s + q.d, 0) === 4)
  const padding = Math.min(
    ticks(p) - 1,
    ...bar.parts.map((line) => {
      let count = 0
      for (const note of line) {
        if (note.p !== 'R' || note.triplet) break
        count += note.d
      }
      return count
    })
  )
  const starts = part.map((_, i) => part.slice(0, i).reduce((s, n) => s + n.d, 0))
  const available = clues.filter(
    (c) =>
      JSON.stringify(p.bars[index].parts[c.part]) === JSON.stringify(bar.parts[c.part]) &&
      !bar.parts[c.part].slice(c.index, c.index + c.count).some((q) => q.triplet || q.tie)
  )
  function update(delta: Partial<Note>) {
    const b = structuredClone(bar)
    Object.assign(b.parts[v][j], delta, { locked: true, confidence: null })
    change(b)
  }
  function setPickup(tick: number) {
    const b = structuredClone(bar)
    b.pickup = tick
    // Both exporters omit only whole rests. Split a rest that straddles the
    // boundary without changing the recording timeline or any pitched onset.
    b.parts.forEach((line, staff) => {
      let start = 0
      for (let k = 0; k < line.length && start < tick; k++) {
        const q = line[k]
        const end = start + q.d
        if (end > tick) {
          const lengths = [...restPieces(tick - start), ...restPieces(end - tick)]
          const extra = lengths.length - 1
          line.splice(
            k,
            1,
            ...lengths.map((d, i) => ({ ...q, d, shift: i ? 0 : q.shift, locked: true, confidence: null }))
          )
          b.slurs = b.slurs.map(([s, a, z]) =>
            s === staff ? [s, a > k ? a + extra : a, z > k ? z + extra : z] : [s, a, z]
          )
          if (staff === v && j > k) pick(j + extra)
          break
        }
        start = end
      }
    })
    change(b)
  }
  function toggleTriplet() {
    const b = structuredClone(bar)
    const line = b.parts[v]
    const first = n.triplet ? j - n.triplet + 1 : j
    if (!n.triplet && n.d === 4) {
      // Only the opening attack inherits lyrics or ornaments. A tie out
      // belongs to the final subdivision, and slurs retain their endpoints.
      const last = { p: n.p, d: 1, tie: n.tie }
      line.splice(j, 1, { ...n, tie: false }, { p: n.p, d: 2 }, last)
      b.slurs = b.slurs.map(([staff, a, z]) =>
        staff === v ? [v, a > j ? a + 2 : a, z >= j ? z + 2 : z] : [staff, a, z]
      )
    }
    line.slice(first, first + 3).forEach((q, i) => {
      q.triplet = n.triplet ? 0 : i + 1
      q.shift = tripletShift(q.triplet)
      if (!n.triplet) q.d = i === 1 ? 2 : 1
      q.locked = true
      q.confidence = null
    })
    change(b)
  }
  function condense({ part: v, index: i, count, kind }: Clue) {
    const b = structuredClone(bar)
    const seq = b.parts[v].slice(i, i + count)
    b.parts[v].splice(i, count, {
      ...seq.at(-1)!,
      d: seq.reduce((s, n) => s + n.d, 0),
      shift: seq[0].shift ?? 0,
      lyric: seq.find((n) => n.lyric)?.lyric ?? '',
      ornament: kind,
      grace: kind === 'appoggiatura' ? seq[0].p : null,
      locked: true,
      confidence: null,
    })
    b.slurs = b.slurs.filter(([voice]) => voice !== v)
    choose(v)
    pick(i)
    change(b)
  }
  return (
    <section className="assign">
      <button
        className="assign-heading"
        onClick={() => toggle(!open)}
        aria-label="Ornaments and timing"
        aria-expanded={open}
      >
        <Music2 size={15} /> Ornaments &amp; timing{' '}
        {available.length > 0 && (
          <small>
            {available.length} possible {available.length === 1 ? 'ornament' : 'ornaments'}
          </small>
        )}
        {open ? <ChevronDown className="end" size={16} /> : <ChevronRight className="end" size={16} />}
      </button>
      {open && (
        <div className="assign-body expression">
          {available.map((c) => (
            <div className="clue" key={c.part + '-' + c.index}>
              <span>
                {names[c.part]} · note {c.index + 1} · possible {c.kind}
                <p>{c.reason}</p>
              </span>
              <button className="outlined end" onClick={() => condense(c)}>
                Condense {c.count} notes
              </button>
            </div>
          ))}
          <div className="row">
            <label>
              Staff
              <select
                aria-label="Expression staff"
                value={v}
                onChange={(e) => {
                  choose(+e.target.value)
                  pick(0)
                }}
              >
                {names.map((s, i) => (
                  <option key={s} value={i}>
                    {s}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Note
              <select aria-label="Expression note" value={j} onChange={(e) => pick(+e.target.value)}>
                {part.map((q, i) => (
                  <option key={i} value={i}>
                    {displayPitch(q.p)} · beat{' '}
                    {Number(beat(starts[i] + tripletShift(q.triplet), p).toFixed(2))}
                    {q.triplet ? ' · triplet ' + q.triplet : ''}
                    {q.tie ? ' · tied' : ''}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Project style
              <select
                aria-label="Ornament style"
                value={style}
                onChange={(e) => setStyle(e.target.value as Props['style'])}
              >
                <option value="measured">Measured</option>
                <option value="florid">Florid</option>
                <option value="restrained">Restrained</option>
                <option value="custom">Custom</option>
              </select>
            </label>
          </div>
          {style === 'custom' && (
            <div className="row">
              <label className="micro-shift">
                Trill speed · {custom[0]} notes per second
                <input
                  aria-label="Trill speed"
                  type="range"
                  min={4}
                  max={18}
                  value={custom[0]}
                  onChange={(e) => configure([+e.target.value, custom[1]])}
                />
              </label>
              <label className="micro-shift">
                Appoggiatura · {custom[1]}% of duration
                <input
                  aria-label="Appoggiatura length"
                  type="range"
                  min={10}
                  max={75}
                  value={custom[1]}
                  onChange={(e) => configure([custom[0], +e.target.value])}
                />
              </label>
            </div>
          )}
          {n && (
            <>
              <div className="row">
                <button
                  className="outlined"
                  disabled={!n.tie && !canTie}
                  aria-pressed={!!n.tie}
                  onClick={() => update({ tie: !n.tie })}
                >
                  {n.tie ? 'Remove tie' : 'Tie to next note'}
                </button>
                <button
                  className="outlined"
                  disabled={!n.triplet && !canGroup}
                  aria-pressed={!!n.triplet}
                  onClick={toggleTriplet}
                >
                  {n.triplet ? 'Remove triplet' : 'Make triplet'}
                </button>
                {index === 0 && (
                  <label>
                    Pickup padding
                    <select
                      aria-label="Pickup padding"
                      value={bar.pickup ?? 0}
                      onChange={(e) => setPickup(+e.target.value)}
                    >
                      <option value={0}>Full bar</option>
                      {Array.from({ length: padding }, (_, i) => (
                        <option key={i} value={i + 1}>
                          {i + 1} silent 16ths · {ticks(p) - i - 1}/16 pickup
                        </option>
                      ))}
                      {(bar.pickup ?? 0) > padding && <option value={bar.pickup}>Check leading rests</option>}
                    </select>
                  </label>
                )}
              </div>
              <p>
                Ties join adjacent equal pitches, including across a barline. Make a triplet from one quarter
                or three notes totaling a quarter. Removing it keeps the three written grid values.
                {index === 0 &&
                  ' Pickup padding uses leading rests shared by all staves. Keep figures and keyboard notes out of that space to export a partial bar.'}
              </p>
              <div className="ornament-buttons">
                {ornaments.map((kind) => (
                  <button
                    key={kind}
                    className="outlined"
                    disabled={n.p === 'R'}
                    aria-pressed={n.ornament === kind}
                    onClick={() => update({ ornament: kind, grace: null })}
                  >
                    {kind}
                  </button>
                ))}
                <button disabled={!n.ornament} onClick={() => update({ ornament: null, grace: null })}>
                  Clear ornament
                </button>
              </div>
              {n.ornament === 'appoggiatura' && (
                <label>
                  Grace pitch (optional)
                  <input
                    style={{ width: 130 }}
                    maxLength={3}
                    value={n.grace ?? ''}
                    placeholder="Upper neighbor"
                    onChange={(e) =>
                      update({ grace: e.target.value.replace(/^./, (x) => x.toUpperCase()) || null })
                    }
                  />
                </label>
              )}
              <label className="micro-shift">
                Free timing · onset {Math.round((n.shift ?? 0) * 100)}% of a sixteenth
                <input
                  type="range"
                  aria-label="Onset offset"
                  min="-49"
                  max="49"
                  value={Math.round((n.shift ?? 0) * 100)}
                  disabled={!j || !!n.triplet}
                  onChange={(e) => update({ shift: +e.target.value / 100 })}
                />
              </label>
              <p>
                {n.triplet
                  ? 'The triplet sets three equal durations.'
                  : !j
                    ? 'Use the bar boundary for the first onset.'
                    : 'Move this onset earlier or later. The preceding duration follows.'}{' '}
                Printed values stay on the {ticks(p)}-slot grid. Listen with Score synth or export MIDI.
              </p>
            </>
          )}
        </div>
      )}
    </section>
  )
}
