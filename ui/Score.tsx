import { memo, useMemo, useRef } from 'react'
import {
  barRatio,
  clamp,
  degree,
  displayPitch,
  names,
  tied,
  ticks,
  tripletShift,
  useSize,
  type Project,
  type Report,
  type Note,
} from './model'
import type { Transport } from './transport'

const acc: Record<string, string> = { '#': '\ue262', b: '\ue260', '': '\ue261' }
const symbol = (n: number) => String.fromCharCode(n)
const digits = (n: number) => symbol(0xe080 + n)
function tripletOffsetAt(part: Note[], tick: number) {
  for (const n of part) {
    if (tick === 0) return tripletShift(n.triplet)
    tick -= n.d
  }
  return 0
}
function staff(
  notes: Note[],
  bass: boolean,
  fifths: number,
  space: number,
  slurs: number[][],
  group: number,
  lowConfidence: boolean,
  previous: Note | undefined,
  following: Note | undefined,
  barWidth: number,
  firstVisible: boolean,
  lastVisible: boolean
) {
  const key: Record<string, string> = {}
  for (const l of (fifths < 0 ? 'BEADGCF' : 'FCGDAEB').slice(0, Math.abs(fifths)))
    key[l] = fifths < 0 ? 'b' : '#'
  const overrides: Record<string, string> = {}
  let t = 0
  const pts = notes.map(({ p, d, triplet }, j) => {
    const start = t + tripletShift(triplet)
    t += d
    const letter = p[0] + p.at(-1),
      current = overrides[letter] ?? key[p[0]] ?? '',
      alter = p.slice(1, -1)
    overrides[letter] = alter
    return {
      p,
      d: triplet ? 2 : d,
      start,
      x: 1.9 + start * space,
      y: p === 'R' ? 0 : ((bass ? 22 : 34) - degree(p)) / 2,
      accidental: p !== 'R' && alter !== current && (j || !tied(previous, notes[j])) ? acc[alter] : '',
    }
  })
  const groups: number[][] = []
  pts.forEach((pt, i) => {
    if (pt.d > 3 || pt.p === 'R') return
    const last = groups.at(-1)
    if (
      last &&
      last.at(-1) === i - 1 &&
      (notes[i].triplet
        ? notes[i].triplet !== 1
        : !notes[i - 1].triplet && Math.floor(pt.start / group) === Math.floor(pts[i - 1].start / group))
    )
      last.push(i)
    else groups.push([i])
  })
  const beams = groups
    .filter((v) => v.length > 1)
    .map((ids) => {
      const first = pts[ids[0]],
        last = pts[ids.at(-1)!]
      const dir = ids.reduce((a, i) => a + pts[i].y, 0) > 0 ? -1 : 1
      const slope = clamp((last.y - first.y) / (last.x - first.x), -0.12, 0.12)
      const base =
        dir * Math.max(...ids.map((i) => dir * (pts[i].y - slope * (pts[i].x - first.x)))) + dir * 3.15
      const height = (i: number) => base + slope * (pts[i].x - first.x)
      return { ids, dir, height }
    })
  function tieArc(start: number, end: number, y: number) {
    const side = y > 0 ? 1 : -1
    const base = y + side * 0.56
    const mid = (start + end) / 2
    const peak = base + side * clamp((end - start) * 0.39, 0.6, 1.65)
    return (
      <path
        className="tie-mark"
        aria-label="Tie"
        d={`M${start} ${base} Q${mid} ${peak} ${end} ${base} Q${mid} ${peak - side * 0.32} ${start} ${base}Z`}
      />
    )
  }
  return (
    <>
      {firstVisible && tied(previous, notes[0]) && tieArc(0.12, pts[0].x - 0.22, pts[0].y)}
      {pts.map(({ p, d, x, y, accidental }, idx) => {
        const beam = beams.find((g) => g.ids.includes(idx))
        const dir = beam?.dir ?? (y > 0 ? -1 : 1),
          stemX = x - dir * 0.54
        const tip = beam ? beam.height(idx) : y + dir * 3.4
        const dot = d === 3 || d === 6 || d === 12
        if (p === 'R')
          return (
            <g key={idx}>
              <text x={x - 0.5} y={d === 16 ? -1 : 0}>
                {symbol(0xe4e3 + Math.floor(Math.log2(16 / d)))}
              </text>
              {dot && <circle cx={x + 1.05} cy={-0.5} r={0.17} />}
            </g>
          )
        return (
          <g key={idx}>
            {tied(notes[idx], notes[idx + 1] ?? following) &&
              tieArc(
                x + 0.22,
                pts[idx + 1] ? pts[idx + 1].x - 0.22 : barWidth + (lastVisible ? -0.08 : 1.68),
                y
              )}
            {notes[idx].ornament && (
              <text
                className="ornament-mark"
                aria-label={notes[idx].ornament!}
                x={x - 0.9}
                y={Math.min(-2.6, y - 1, tip - 0.55)}
                fontSize="3.1"
              >
                {
                  ({ trill: '\ue566', turn: '\ue567', mordent: '\ue56d', appoggiatura: '\ue560' } as const)[
                    notes[idx].ornament!
                  ]
                }
              </text>
            )}
            {lowConfidence && !notes[idx].locked && (notes[idx].confidence ?? 1) < 0.65 && (
              <circle
                className="uncertain-note"
                cx={x}
                cy={y}
                r={0.94}
                fill="#ffb129"
                fillOpacity={0.5}
                stroke="#ad5708"
                strokeWidth=".12"
                aria-label={
                  displayPitch(p) + ' · ' + Math.floor(notes[idx].confidence! * 100 + 1e-9) + '% confidence'
                }
              />
            )}
            {Array.from({ length: Math.max(0, Math.floor(Math.abs(y)) - 2) }, (_, k) => (
              <path
                className="ledger"
                key={k}
                d={'M' + (x - 0.96) + ' ' + Math.sign(y) * (3 + k) + 'h1.92'}
              />
            ))}
            {accidental && (
              <text textAnchor="end" x={x - 0.76} y={y}>
                {accidental}
              </text>
            )}
            <text x={x - (d === 16 ? 0.83 : 0.59)} y={y}>
              {d === 16 ? '\ue0a2' : d >= 8 ? '\ue0a3' : '\ue0a4'}
            </text>
            {d < 16 && (
              <path
                stroke="currentColor"
                strokeWidth=".13"
                d={'M' + stemX + ' ' + y + 'V' + (tip + dir * 0.01)}
              />
            )}
            {dot && <circle cx={x + 1.08} cy={Number.isInteger(y) ? y - 0.5 : y} r=".17" />}
            {d < 4 && !beam && (
              <text x={stemX - 0.06} y={tip}>
                {symbol(0xe240 + (d === 1 ? 2 : 0) + (dir > 0 ? 1 : 0))}
              </text>
            )}
          </g>
        )
      })}
      {notes.map((n, i) => {
        if (n.triplet !== 1 || !pts[i + 2]) return null
        const members = pts.slice(i, i + 3)
        const beam = beams.find((b) => b.ids.includes(i) && b.ids.includes(i + 2))
        const dir = beam?.dir ?? -1
        const x1 = members[0].x - 0.45,
          x2 = members[2].x + 0.45
        const mid = beam ? (x1 + x2) / 2 - dir * 0.54 : (x1 + x2) / 2
        const height = beam
          ? (beam.height(i) + beam.height(i + 2)) / 2 + dir * 1.11
          : Math.min(-3.4, ...members.map((pt) => pt.y - (pt.y > 0 ? 4.4 : 1.2)))
        return (
          <g key={i} className="triplet-mark" aria-label="Eighth-note triplet">
            {!beam && (
              <path
                stroke="currentColor"
                fill="none"
                strokeWidth=".12"
                d={`M${x1} ${height + 0.5}v-.5H${mid - 0.75}M${mid + 0.75} ${height}H${x2}v.5`}
              />
            )}
            <text
              x={mid}
              y={height + 0.54}
              textAnchor="middle"
              fontFamily="var(--serif)"
              fontSize="1.8"
              fontStyle="italic"
              fontWeight="600"
            >
              3
            </text>
          </g>
        )
      })}
      {beams.map(({ ids, dir, height }, i) => {
        const beam = (a: number, b: number, o: number, hook = 1) => {
          const x1 = pts[a].x - dir * 0.54,
            x2 = x1 + (pts[b].x - pts[a].x) * hook
          const y1 = height(a) - dir * o,
            y2 = y1 + (height(b) - height(a)) * hook
          return (
            <path
              key={a + '-' + o}
              d={
                'M' +
                x1 +
                ' ' +
                y1 +
                'L' +
                x2 +
                ' ' +
                y2 +
                'v' +
                -dir * 0.5 +
                'L' +
                x1 +
                ' ' +
                (y1 - dir * 0.5) +
                'Z'
              }
            />
          )
        }
        return (
          <g key={i}>
            {beam(ids[0], ids.at(-1)!, 0)}
            {ids.map((a, j) =>
              pts[a].d === 1
                ? pts[ids[j + 1]]?.d === 1
                  ? beam(a, ids[j + 1], 0.76)
                  : pts[ids[j - 1]]?.d === 1
                    ? null
                    : beam(a, ids[j + 1] ?? ids[j - 1], 0.76, 0.42)
                : null
            )}
          </g>
        )
      })}
      {slurs.map(([, a, b], i) => {
        const u = pts[a],
          v = pts[b]
        if (!u || !v) return null
        const up = u.y + v.y <= 0 ? -1 : 1
        const y1 = u.y + up * 0.91,
          y2 = v.y + up * 0.91
        const mid = (u.x + v.x) * 0.5
        const arch = up * Math.max(...pts.slice(a, b + 1).map((q) => up * q.y)) + up * 3
        return (
          <path
            key={i}
            d={
              'M' +
              u.x +
              ' ' +
              y1 +
              ' Q' +
              mid +
              ' ' +
              arch +
              ' ' +
              v.x +
              ' ' +
              y2 +
              ' Q' +
              mid +
              ' ' +
              (arch - up * 0.37) +
              ' ' +
              u.x +
              ' ' +
              y1
            }
          />
        )
      })}
    </>
  )
}

function header(v: number, fifths: number, meter: string, width: number, first: boolean) {
  const bass = v === 3
  const ys = fifths < 0 ? [0, -1.5, 0.5, -1, 1, -0.5, 1.5] : [-2, -0.5, -2.5, -1, 0.5, -1.5, 0]
  return (
    <g>
      <path
        d={[-2, -1, 0, 1, 2].map((y) => 'M0 ' + y + 'H' + width).join('')}
        stroke="currentColor"
        strokeWidth=".089"
      />
      <text x={0.77} y={bass ? -1 : 1}>
        {bass ? '\ue062' : '\ue050'}
      </text>
      {ys.slice(0, Math.abs(fifths)).map((y, j) => (
        <text key={j} x={4.25 + j * 0.98} y={y + (bass ? 1 : 0)}>
          {acc[fifths < 0 ? 'b' : '#']}
        </text>
      ))}
      {first && (
        <g>
          <text x={4.75 + Math.abs(fifths)} y={-1}>
            {digits(+meter[0])}
          </text>
          <text x={4.75 + Math.abs(fifths)} y={1}>
            {digits(+meter[2])}
          </text>
        </g>
      )}
    </g>
  )
}
type Layout = {
  lyricGap: number
  lowConfidence: boolean
  w: number
  h: number
  g: number
  left: number
  headerW: number
  bw: number
  from: number
  count: number
}
function LyricLine({
  notes,
  y,
  g,
  space,
  bw,
}: {
  notes: Note[]
  y: number
  g: number
  space: number
  bw: number
}) {
  let tick = 0
  const labels = notes.flatMap((n) => {
    const x = g * (1.9 + (tick + tripletShift(n.triplet)) * space)
    tick += n.d
    return n.p !== 'R' && n.lyric?.trim() ? [{ x, text: n.lyric }] : []
  })
  return labels.map(({ x, text }, i) => {
    // Keep the syllable under its onset. Long text can occupy a melisma but
    // must stop before the next syllable and before the right barline.
    const left = Math.max(1, x - g)
    const right = i + 1 < labels.length ? labels[i + 1].x - g : bw - 2
    const width = Math.max(1, right - left - 2)
    const size = clamp(Math.min(g * 1.8, width / (text.length * 0.68)), 10, 16)
    return (
      <foreignObject key={i} x={left} y={y - size * 0.625} width={width} height={size * 1.35} fontSize={size}>
        <span className="score-lyric">{text}</span>
      </foreignObject>
    )
  })
}
const scoreY = (v: number, h: number, g: number) => 6.6 * g + ((h - 15.5 * g) / 3) * v
const Engraving = memo(
  function Engraving({ p, r, layout }: { p: Project; r: Report; layout: Layout }) {
    const { w, h, g, left, headerW, bw, from, count, lyricGap } = layout
    const ys = names.map((_, v) => scoreY(v, h - lyricGap, g) + (v ? lyricGap : 0))
    const end = left + headerW + bw * count
    const width = (end - left) / g
    const flags = r.flags.filter((f) => f.bar >= from && f.bar < from + count)
    return (
      <svg className="engraving" width={w} height={h}>
        {ys.map((y, v) => (
          <g key={v}>
            <text
              className="staff-name"
              x={left - 17}
              y={y + 5}
              textAnchor="end"
              fontSize={clamp(1.8 * g, 13, 18)}
            >
              {v === 3 ? 'Continuo' : names[v]}
            </text>
            <g transform={'translate(' + left + ',' + y + ') scale(' + g + ')'}>
              {header(v, r.fifths, p.meter, width, from === 0)}
            </g>
          </g>
        ))}
        <path
          d={'M' + left + ' ' + (ys[0] - 2 * g) + 'V' + (ys[3] + 2 * g)}
          stroke="currentColor"
          strokeWidth={1}
        />
        <path
          d={
            'M' +
            (left + 1) +
            ' ' +
            (ys[1] - 2.6 * g) +
            'q-1 4 -6 5V' +
            (ys[2] + 2 * g) +
            'q5 1 6 5q-2 -3 -3 -5V' +
            (ys[1] - 2.6 * g + 5) +
            'Z'
          }
        />
        {p.bars.slice(from, from + count).map((b, i) => {
          const x = left + headerW + i * bw,
            space = (bw / g - 2.1) / ticks(p)
          const flag = flags.find((f) => f.bar === i + from)
          return (
            <g key={i} transform={'translate(' + x + ',0)'}>
              <path
                stroke="currentColor"
                strokeWidth={1.02}
                d={'M' + bw + ' ' + (ys[0] - 2 * g) + 'V' + (ys[3] + 2 * g)}
              />
              {i + from + 1 === p.bars.length && (
                <path
                  stroke="currentColor"
                  strokeWidth={3}
                  d={'M' + (bw - 4) + ' ' + (ys[0] - 2 * g) + 'V' + (ys[3] + 2 * g)}
                />
              )}
              {flag && (
                <circle
                  cx={bw - 12}
                  cy={1.55 * g}
                  r={3.5}
                  fill={flag.weight === 3 ? '#e57969' : flag.weight === 2 ? '#d9973b' : '#8275c5'}
                />
              )}
              {b.parts.map((part, v) => (
                <g key={v} transform={'translate(0,' + ys[v] + ') scale(' + g + ')'}>
                  {staff(
                    part,
                    v === 3,
                    r.fifths,
                    space,
                    b.slurs.filter((s) => s[0] === v),
                    p.meter === '6/8' ? 6 : 8,
                    layout.lowConfidence,
                    p.bars[i + from - 1]?.parts[v].at(-1),
                    p.bars[i + from + 1]?.parts[v][0],
                    bw / g,
                    i === 0,
                    i === count - 1
                  )}
                </g>
              ))}
              {lyricGap > 0 && (
                <LyricLine notes={b.parts[0]} y={(ys[0] + ys[1]) / 2} g={g} space={space} bw={bw} />
              )}
              {Object.entries(b.figures).map(([t, value]) => {
                const stack = value.split('/'),
                  font = Math.min(1.72 * g, 16, (3.5 * g) / stack.length)
                return (
                  <text key={t} textAnchor="middle" className="figures" fontSize={font}>
                    {stack.map((s, j) => (
                      <tspan
                        key={j}
                        x={g * (1.9 + (Number(t) + tripletOffsetAt(b.parts[3], Number(t))) * space)}
                        y={ys[3] + 3.1 * g + font * (j + 1) * 0.94}
                      >
                        {displayPitch(s)}
                      </tspan>
                    ))}
                  </text>
                )
              })}
            </g>
          )
        })}
      </svg>
    )
  },
  (a, b) => a.p === b.p && a.r === b.r && JSON.stringify(a.layout) === JSON.stringify(b.layout)
)

export function Score({
  p,
  r,
  tr,
  zoom,
  edit,
  lowConfidence = false,
}: {
  p: Project
  r: Report
  tr: Transport
  zoom: number
  edit: (i: number) => void
  lowConfidence?: boolean
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [W, H] = useSize(ref)
  // Reserve a stable text lane on every system of a vocal project so the
  // staves don't jump when the playhead reaches a passage without lyrics.
  const lyrics = useMemo(
    () => p.bars.some((b) => b.parts[0].some((n) => n.p !== 'R' && n.lyric?.trim())),
    [p]
  )
  const g = clamp(Math.min(H / (lyrics ? 46 : 42), W / 70), 6.7, 10) * zoom
  const left = Math.round(clamp(W * 0.105, 88, 123)),
    margin = 24
  const w = Math.max(W, Math.ceil(left + margin + (29 + Math.abs(r.fifths)) * g))
  const count = Math.min(
    p.bars.length,
    Math.max(1, Math.round((w - left - margin - (7 + Math.abs(r.fifths)) * g) / ((lyrics ? 28 : 21.5) * g)))
  )
  const stride = Math.max(1, count - 1)
  const windowStart = useRef({ count: 0, from: 0 })
  if (
    count !== windowStart.current.count ||
    tr.bar < windowStart.current.from ||
    tr.bar >= windowStart.current.from + count
  ) {
    windowStart.current = {
      count,
      from: Math.min(p.bars.length - count, Math.floor(tr.bar / stride) * stride),
    }
  }
  const from = windowStart.current.from
  const lyricGap = lyrics ? 4 * g : 0
  const h = Math.max(H, 40 * g + lyricGap)
  const headerW = (5.2 + Math.abs(r.fifths) + (from === 0 ? 2.4 : 0)) * g
  const bw = (w - left - headerW - margin) / count
  const x = left + headerW + (tr.bar - from) * bw
  const layout = { w, h, g, left, headerW, bw, from, count, lowConfidence, lyricGap }
  return (
    <div className="score-page" ref={ref}>
      {W > 0 && (
        <div style={{ width: w, height: h, position: 'relative' }}>
          <div className="selected-bar" style={{ left: x, width: bw, top: g * 2.65, bottom: g * 1.05 }} />
          <Engraving p={p} r={r} layout={layout} />
          {Array.from({ length: count }, (_, i) => i + from).map((n, i) => (
            <button
              key={n}
              className={'bar-target ' + (n === tr.bar ? 'current' : '')}
              onClick={() => tr.seek(p.starts[n])}
              onDoubleClick={() => edit(n)}
              aria-label={'Select bar ' + (n + 1)}
              title={'Bar ' + (n + 1) + ' · Double-click to edit'}
              style={{ left: left + headerW + bw * i, width: bw }}
            >
              <span style={{ top: g * 1.55 }}>{n + 1}</span>
            </button>
          ))}
          <div
            className="score-line"
            style={{ left: x + bw * barRatio(p, tr.bar, tr.time), top: g * 2.65, bottom: 1.15 * g }}
          />
        </div>
      )}
    </div>
  )
}
