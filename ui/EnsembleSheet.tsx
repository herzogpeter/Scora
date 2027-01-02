import { useEffect, useRef, type RefObject, type KeyboardEvent } from 'react'
import { lengthOf, type EnsembleNote, type Measure, type Track } from './ensembleTypes'
import { useSize } from './model'

const letters = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B']
const flats = ['C', 'D♭', 'D', 'E♭', 'E', 'F', 'G♭', 'G', 'A♭', 'A', 'B♭', 'B']
const mod = (p: number) => ((p % 12) + 12) % 12
export function pitchName(p: number, flat = false) {
  return (flat ? flats : letters)[mod(p)] + (Math.floor(p / 12) - 1)
}
const symbols = {
  treble: ['\ue050', 1, 34],
  bass: ['\ue062', -1, 22],
  alto: ['\ue05c', 0, 28],
  tenor: ['\ue05c', -1, 26],
  percussion: ['\ue069', 0, 0],
  tab: ['\ue06d', 0, 0],
} as const
const digits = (s: string) => [...s].map((c) => String.fromCharCode(0xe080 + Number(c))).join('')
const drumPositions: Record<number, number> = {
  35: 2,
  36: 1.5,
  37: -0.5,
  38: -0.5,
  39: 0,
  40: -0.5,
  41: 1,
  42: -2.5,
  43: 1,
  44: 2.5,
  45: 0.5,
  46: -2.5,
  47: 0,
  48: -1,
  49: -3,
  50: -1.5,
  51: -2,
}
function activate(e: KeyboardEvent, fn: () => void) {
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault()
    e.stopPropagation()
    fn()
  }
}
function mark(track: Track, n: EnsembleNote, flat: boolean) {
  const p = n.pitch - track.transpose
  const name = pitchName(p, flat)
  if (track.clef === 'tab') {
    const s = n.string ?? track.strings.findIndex((open) => n.pitch >= open) + 1
    return {
      y: s ? (s - (track.strings.length + 1) / 2) * 9 : 0,
      label: String(n.fret ?? (s ? n.pitch - track.strings[s - 1] : '?')),
      acc: '',
    }
  }
  if (track.clef === 'percussion')
    return { y: (drumPositions[n.pitch] ?? 0) * 9, label: n.pitch >= 42 ? '\ue0a9' : '\ue0a4', acc: '' }
  const degree = Math.floor(p / 12) * 7 - 7 + 'CDEFGAB'.indexOf(name[0])
  const acc = name[1] === '♯' ? '\ue262' : name[1] === '♭' ? '\ue260' : ''
  return {
    y: (symbols[track.clef][2] - degree) * 4.5,
    acc,
    label: n.duration >= 4 ? '\ue0a2' : n.duration >= 2 ? '\ue0a3' : '\ue0a4',
  }
}

export function EnsembleSheet({
  tracks,
  bar,
  current,
  selected,
  select,
  highlight,
  marker,
  markers,
}: {
  tracks: Track[]
  bar: Measure
  current: string
  selected?: string
  select: (track: string, id?: string) => void
  highlight: boolean
  marker?: RefObject<SVGLineElement | null>
  markers?: Map<string, 'added' | 'removed'>
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const target = ref.current?.querySelector(
      selected ? '[aria-pressed="true"]' : '[data-current-staff] rect'
    )
    target?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [selected, current])
  const [available] = useSize(ref)
  const len = lengthOf(bar.meter)
  const flat = /^(?:[A-G]b |F major|[CDFG] minor)/.test(bar.key)
  const unit = [...new Set(bar.notes.map((n) => n.start))].sort((a, b) => a - b)
  const width = Math.max(available, 540, 224 + unit.length * 34, 247 + Number(bar.meter.split('/')[0]) * 20)
  const x = (start: number) => 203 + ((width - 247) * start) / len
  let height = 15
  const rows = tracks.map((track) => {
    const nearby = new Map<string, number>()
    const notes = bar.notes
      .filter((n) => n.track === track.id)
      .sort((a, b) => a.start - b.start || a.pitch - b.pitch)
      .map((n) => {
        const glyph = mark(track, n, flat)
        const k = n.start + '_' + glyph.y
        const extra = nearby.has(k)
          ? nearby.get(k)! + 1
          : nearby.get(n.start + '_' + (glyph.y + 4.5)) === 0
            ? 1
            : 0
        nearby.set(k, extra)
        return { n, extra, ...glyph }
      })
    const above = Math.max(65, ...notes.map((g) => -g.y + 40))
    const below = Math.max(65, ...notes.map((g) => g.y + 40))
    const top = height
    const mid = height + above
    height += above + below
    return { track, notes, mid, top, above, below }
  })
  const meter = bar.meter.split('/')
  return (
    <div ref={ref}>
      <svg
        xmlns="http://www.w3.org/2000/svg"
        className="ens-sheet"
        width={width}
        height={height + 12}
        aria-label="Ensemble score"
      >
        <g className="ens-beats" pointerEvents="none">
          {Array.from({ length: Number(meter[0]) }, (_, i) => {
            const at = x((i * len) / Number(meter[0]))
            return (
              <g key={i}>
                <path
                  d={'M' + at + ' 15V' + height}
                  stroke={i ? '#766f6126' : '#7752b855'}
                  strokeDasharray="2 5"
                />
                <text className="ens-hint" x={at} y={12} textAnchor="middle" fontWeight={i ? 400 : 700}>
                  {i + 1}
                </text>
              </g>
            )
          })}
        </g>
        {bar.chords.map((c, i) => (
          <text key={i} x={x(c.start)} y={28} className="ens-lyric" fontWeight="600">
            {c.symbol}
          </text>
        ))}
        {rows.map(({ track, notes, mid, top, above, below }) => {
          const [clef, clefY] = symbols[track.clef]
          const tab = track.clef === 'tab'
          const lines = tab ? Math.max(1, track.strings.length) : 5
          const yBound = (lines - 1) * 4.5
          return (
            <g key={track.id}>
              <g
                role="button"
                tabIndex={0}
                data-current-staff={current === track.id ? '' : undefined}
                aria-label={'Select staff ' + track.name}
                onClick={() => select(track.id)}
                onKeyDown={(e) => activate(e, () => select(track.id))}
              >
                <rect
                  x={10}
                  y={top + 4}
                  width={width - 20}
                  height={above + below - 8}
                  rx={6}
                  fill={current === track.id ? '#876bfa15' : 'transparent'}
                />
                <text className="ens-staff" x={114} y={mid + 4} textAnchor="end">
                  <title>{track.name}</title>
                  {track.name.length > 14 ? track.name.slice(0, 12) + '…' : track.name}
                </text>
                <path
                  stroke="currentColor"
                  strokeWidth={0.8}
                  d={
                    Array.from(
                      { length: lines },
                      (_, i) => 'M124 ' + (mid - yBound + i * 9) + 'H' + (width - 25)
                    ).join(' ') +
                    ' M124 ' +
                    (mid - yBound) +
                    'v' +
                    2 * yBound +
                    ' M' +
                    (width - 25) +
                    ' ' +
                    (mid - yBound) +
                    'v' +
                    2 * yBound
                  }
                />
                <text x={131} y={mid + clefY * 9}>
                  {clef}
                </text>
                {meter.map((q, i) => (
                  <text key={i} x={171} y={mid - 9 + 18 * i} textAnchor="middle">
                    {digits(q)}
                  </text>
                ))}
                {!notes.length && (
                  <text x={x(len / 2)} y={mid - 9}>
                    {'\ue4e3'}
                  </text>
                )}
              </g>
              {notes.map(({ n, y, label, acc, extra }) => {
                const cx = x(n.start) + extra * 11
                const cy = mid + y
                const sign = n.voice > 1 ? (n.voice % 2 ? -1 : 1) : y < 0 ? 1 : -1
                const stem = -sign * 4.9
                const low = highlight && !n.locked && (n.confidence ?? 1) < 0.65
                const active = selected === n.id
                const change = markers?.get(n.id)
                const title =
                  track.name +
                  ' · ' +
                  pitchName(n.pitch) +
                  ' · ' +
                  Number((n.start + 1).toFixed(3)) +
                  ' · voice ' +
                  n.voice
                return (
                  <g
                    key={n.id}
                    role="button"
                    tabIndex={0}
                    aria-label={change ? change + ' · ' + title : title}
                    data-change={change}
                    aria-pressed={active}
                    transform={'translate(' + cx + ',' + cy + ')'}
                    color={
                      change ? (change === 'added' ? '#006549' : '#9b302f') : active ? '#6040bd' : undefined
                    }
                    onClick={() => select(track.id, n.id)}
                    onKeyDown={(e) => activate(e, () => select(track.id, n.id))}
                  >
                    <title>{title}</title>
                    {!tab &&
                      Array.from({ length: Math.max(0, Math.floor(Math.abs(y) / 9) - 2) }, (_, i) => (
                        <path
                          stroke="currentColor"
                          key={i}
                          d={'M-8 ' + (Math.sign(y) * (27 + i * 9) - y) + 'h16'}
                        />
                      ))}
                    <circle
                      r={change ? 12 : 10}
                      fill={
                        change
                          ? change === 'added'
                            ? '#9ee4c8'
                            : '#ffc7bd'
                          : active
                            ? '#b39aff8c'
                            : low
                              ? '#f5b541a8'
                              : 'transparent'
                      }
                    />
                    {change && (
                      <text x={-15} y={-11} className="ens-hint" fontWeight={700}>
                        {change === 'added' ? '+' : '−'}
                      </text>
                    )}
                    {tab ? (
                      <text
                        className="ens-lyric"
                        y={5}
                        textAnchor="middle"
                        stroke="#f9f6ef"
                        strokeWidth="3"
                        paintOrder="stroke"
                      >
                        {label}
                      </text>
                    ) : (
                      <>
                        {acc && (
                          <text x={-7} textAnchor="end">
                            {acc}
                          </text>
                        )}
                        <text x={n.duration >= 4 ? -7.5 : -5.4}>{label}</text>
                        {n.duration < 4 && (
                          <path d={'M' + stem + ' 0v' + sign * 29} stroke="currentColor" strokeWidth="1.25" />
                        )}
                        {n.duration < 1 && !n.tuplet && (
                          <text x={stem - 0.5} y={sign * 29}>
                            {String.fromCharCode(
                              0xe240 + (n.duration < 0.25 ? 4 : n.duration < 0.5 ? 2 : 0) + (sign > 0 ? 1 : 0)
                            )}
                          </text>
                        )}
                        {[0.375, 0.75, 1.5, 3].includes(n.duration) && (
                          <circle cx={10} cy={y % 9 === 0 ? -4.5 : 0} r={1.6} />
                        )}
                        {n.tie && (
                          <path
                            d={
                              'M5 4q' +
                              Math.max(4, (x(n.start + n.duration) - cx - 9) / 2) +
                              ' 10 ' +
                              Math.max(8, x(n.start + n.duration) - cx - 9) +
                              ' 0'
                            }
                            stroke="currentColor"
                            fill="none"
                          />
                        )}
                      </>
                    )}
                    {n.lyric && (
                      <text y={below - y - 9} className="ens-lyric" textAnchor="middle">
                        {n.lyric}
                      </text>
                    )}
                    {(n.cents !== 0 || n.tuplet !== 0) && (
                      <text y={-above - y + 19} className="ens-hint" textAnchor="middle">
                        {[n.tuplet || '', n.cents ? (n.cents > 0 ? '+' : '') + n.cents + '¢' : ''].join(' ')}
                      </text>
                    )}
                  </g>
                )
              })}
            </g>
          )
        })}
        <line
          ref={marker}
          data-width={width}
          pointerEvents="none"
          visibility="hidden"
          y1={34}
          y2={height}
          stroke="#7653d1"
          strokeWidth={2}
        />
      </svg>
    </div>
  )
}
