import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react'
import { ChevronLeft, ChevronRight, Minus, Plus, Scan } from 'lucide-react'
import {
  barAt,
  beat,
  clamp,
  colors,
  media,
  midi,
  position,
  ticks,
  timeAt,
  useSize,
  type Flag,
  type Project,
} from './model'
import type { Transport } from './transport'
import './chart-tools.css'

type WindowRange = { start: number; span: number }

function stamp(sec: number) {
  const ms = Math.round(sec * 1000)
  return (
    [Math.floor(ms / 60000), Math.floor(ms / 1000) % 60].map((n) => String(n).padStart(2, '0')).join(':') +
    '.' +
    String(ms % 1000).padStart(3, '0')
  )
}

// Both views keep an independent inspection window while sharing a single recording clock.
function useTimeWindow(
  ref: RefObject<HTMLDivElement | null>,
  tr: Transport,
  natural: WindowRange,
  focus?: Flag | null
) {
  const [manual, setManual] = useState<WindowRange | null>(null)
  const [cursor, hover] = useState<number | null>(null)
  const drag = useRef<{ window: WindowRange; x: number; pan: boolean; natural: boolean } | null>(null)
  const max = tr.total
  const min = Math.min(0.25, max)
  function fit(start: number, length: number) {
    const span = clamp(length, min, max)
    return { start: clamp(start, 0, max - span), span }
  }
  const range = manual ?? natural
  const window = fit(range.start, range.span)
  const { start, span } = window
  const end = start + span
  const ratio = (sec: number) => (sec - start) / span
  const zoom = (factor: number, x = ratio(tr.time)) => {
    const next = clamp(span / factor, min, max)
    const anchor = x >= 0 && x <= 1 ? x : 0.5
    setManual(fit(start + (span - next) * anchor, next))
  }
  const pan = (fraction: number) => setManual(fit(start + span * fraction, span))
  // Deliberate panning while stopped can move the playhead off screen. Follow again
  // on next seek/play, moving only when the playhead actually leaves the viewport.
  useLayoutEffect(() => {
    if (!manual || drag.current) return
    if (tr.time < start || tr.time >= end) setManual(fit(tr.time - 0.18 * span, span))
  }, [tr.time, tr.playing, max, focus])
  useEffect(() => {
    const element = ref.current
    if (!element) return
    function wheel(e: WheelEvent) {
      e.preventDefault()
      const mul = e.deltaMode === 1 ? 20 : e.deltaMode === 2 ? element!.clientWidth : 1
      if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY))
        pan(((e.deltaX || e.deltaY) * mul) / element!.clientWidth)
      else zoom(2 ** clamp((-e.deltaY * mul) / 260, -2, 2), position(e.clientX, element!))
    }
    element.addEventListener('wheel', wheel, { passive: false })
    return () => element.removeEventListener('wheel', wheel)
  }, [start, span, max])
  const interactions = {
    'data-start': start,
    'data-end': end,
    role: 'slider',
    tabIndex: 0,
    'aria-valuemin': 0,
    'aria-valuemax': max,
    'aria-valuenow': tr.time,
    'aria-valuetext': stamp(tr.time),
    'aria-description':
      'Scroll or use + and − to zoom. Shift-drag or use arrows to pan. Shift and arrows seek 10 ms. Press 0 to reset.',
    onKeyDown(e: React.KeyboardEvent) {
      if (e.altKey || e.ctrlKey || e.metaKey) return
      switch (e.key) {
        case 'ArrowLeft':
        case 'ArrowRight': {
          const dir = e.key === 'ArrowLeft' ? -1 : 1
          if (e.shiftKey) tr.seek(tr.time + dir * 0.01)
          else pan(dir / 4)
          break
        }
        case 'Home':
          tr.seek(0)
          break
        case 'End':
          tr.seek(max)
          break
        case '0':
          setManual(null)
          break
        case '=':
        case '+':
          zoom(2)
          break
        case '-':
          zoom(0.5)
          break
        default:
          return
      }
      e.preventDefault()
      e.stopPropagation()
    },
    onPointerDown(e: React.PointerEvent<HTMLDivElement>) {
      if (e.button !== 0) return
      e.currentTarget.focus({ preventScroll: true })
      e.currentTarget.setPointerCapture(e.pointerId)
      const x = position(e.clientX, e.currentTarget)
      drag.current = { window, x, pan: e.shiftKey, natural: manual === null }
      setManual(window)
      if (!e.shiftKey) tr.seek(start + x * span)
    },
    onPointerMove(e: React.PointerEvent<HTMLDivElement>) {
      const x = position(e.clientX, e.currentTarget)
      hover(x)
      const action = drag.current
      if (!action || !e.currentTarget.hasPointerCapture(e.pointerId)) return
      if (action.pan)
        setManual(fit(action.window.start + (action.x - x) * action.window.span, action.window.span))
      else tr.seek(action.window.start + x * action.window.span)
    },
    onLostPointerCapture() {
      if (drag.current?.natural && !drag.current.pan) setManual(null)
      drag.current = null
    },
    onPointerLeave() {
      hover(null)
    },
  }
  const controls = (name: string) => (
    <div className="time-tools" role="group" aria-label={name + ' controls'}>
      <button
        aria-label={'Pan ' + name + ' left'}
        title="Pan left (← or Shift-drag)"
        disabled={start <= 0}
        onClick={() => pan(-0.25)}
      >
        <ChevronLeft />
      </button>
      <button
        aria-label={'Zoom out ' + name}
        title="Zoom out (−)"
        disabled={span >= max}
        onClick={() => zoom(0.5)}
      >
        <Minus />
      </button>
      <button
        className="time-reset"
        aria-label={'Reset ' + name}
        title="Reset zoom and follow playback (0)"
        onClick={() => setManual(null)}
      >
        {manual ? span >= 60 ? (span / 60).toFixed(1) + 'm' : span.toFixed(span < 5 ? 2 : 1) + 's' : <Scan />}
      </button>
      <button
        aria-label={'Zoom in ' + name}
        title="Zoom in (+ or scroll)"
        disabled={span <= min}
        onClick={() => zoom(2)}
      >
        <Plus />
      </button>
      <button
        aria-label={'Pan ' + name + ' right'}
        title="Pan right (→ or Shift-drag)"
        disabled={end >= max}
        onClick={() => pan(0.25)}
      >
        <ChevronRight />
      </button>
    </div>
  )
  return { start, span, end, cursor, ratio, interactions, controls }
}

// Imported working copies are fixed-format 22,050 Hz mono 16-bit PCM WAVs.
// Request only the visible sample range once the overview peaks are too coarse.
function usePeaks(peaks: number[], tr: Transport, start: number, end: number, count: number) {
  const [detail, setDetail] = useState<{ key: string; values: number[] }>()
  const recorded = tr.audio.current?.duration
  const duration = recorded && Number.isFinite(recorded) ? recorded : tr.total
  const first = Math.floor(start * 22050)
  const last = Math.ceil(end * 22050)
  const key = [tr.src, first, last, count].join(',')
  const refine =
    start < duration && ((end - start) * peaks.length) / duration < count && last - first <= 22050 * 60
  useEffect(() => {
    if (!refine || count < 1) return
    const request = new AbortController()
    const id = window.setTimeout(async () => {
      try {
        const res = await fetch(tr.src, {
          signal: request.signal,
          headers: { Range: 'bytes=' + (44 + first * 2) + '-' + (43 + last * 2) },
        })
        if (res.status !== 206) {
          await res.body?.cancel()
          return
        }
        const pcm = new Int16Array(await res.arrayBuffer())
        const values = Array(count).fill(0)
        for (let i = 0; i < pcm.length; i++) {
          const j = Math.floor((i * count) / (last - first))
          values[j] = Math.max(values[j], Math.abs(pcm[i]))
        }
        const scale = 255 / Math.max(1, ...values)
        if (!request.signal.aborted) setDetail({ key, values: values.map((x) => x * scale) })
      } catch {
        /* Keep the server's overview if byte ranges aren't available. */
      }
    }, 70)
    return () => {
      window.clearTimeout(id)
      request.abort()
    }
  }, [key, refine])
  return useMemo(() => {
    if (refine && detail?.key === key) return detail.values
    const index = (i: number) => Math.floor(((start + (i * (end - start)) / count) * peaks.length) / duration)
    return Array.from({ length: count }, (_, i) => {
      const a = index(i)
      return Math.max(0, ...peaks.slice(a, Math.max(a + 1, index(i + 1))))
    })
  }, [peaks, key, duration, detail, refine])
}

export function Waveform({ peaks, tr }: { peaks: number[]; tr: Transport }) {
  const ref = useRef<HTMLDivElement>(null)
  const [w, h] = useSize(ref)
  const view = useTimeWindow(ref, tr, { start: 0, span: tr.total })
  const { start, end, span, cursor } = view
  const ratio = view.ratio(tr.time)
  const values = usePeaks(peaks, tr, start, end, Math.floor(w / 3))
  const bars = useMemo(
    () =>
      values
        .map((v, i) => {
          const height = Math.max(2, (v / 255) * h * 0.95)
          return 'M' + (i * 3 + 1) + ' ' + (h - height) / 2 + 'v' + height
        })
        .join(''),
    [values, h]
  )
  return (
    <div className="wave-strip">
      <div className="wave" ref={ref} aria-label="Recording position" {...view.interactions}>
        <svg width="100%" height="100%">
          <clipPath id="progress">
            <rect width={w * clamp(ratio, 0, 1)} height={h} />
          </clipPath>
          <path stroke="#575961" strokeWidth="1.8" strokeLinecap="round" d={bars} />
          <path
            stroke="var(--accent)"
            strokeWidth="1.8"
            strokeLinecap="round"
            d={bars}
            clipPath="url(#progress)"
          />
          <path d={'M' + w * ratio + ' 0v' + h} stroke="var(--accent)" strokeWidth="2" />
        </svg>
        {cursor !== null && <span style={{ left: cursor * 100 + '%' }}>{stamp(start + cursor * span)}</span>}
      </div>
      {view.controls('waveform')}
    </div>
  )
}

const palette = [
  [9, 10, 25],
  [17, 17, 45],
  [32, 25, 75],
  [65, 37, 114],
  [107, 45, 135],
  [173, 55, 130],
  [224, 76, 102],
  [255, 133, 81],
  [255, 193, 102],
  [255, 236, 166],
]
const LUT = Array.from({ length: 256 }, (_, n) => {
  const point = (n * (palette.length - 1)) / 255
  const i = Math.min(palette.length - 2, Math.floor(point))
  return palette[i].map((v, j) => Math.round(v + (palette[i + 1][j] - v) * (point - i)))
})
const ruler = 26
const Heat = memo(function Heat({
  p,
  start,
  duration,
  from,
  to,
  w,
  h,
  overlay,
  visible,
}: {
  p: Project
  start: number
  duration: number
  from: number
  to: number
  w: number
  h: number
  overlay: boolean
  visible: number
}) {
  const ref = useRef<HTMLCanvasElement>(null)
  const [img, loaded] = useState<HTMLImageElement>()
  const src = media(p, 'spectrum.png')
  useEffect(() => {
    const image = new Image()
    image.onload = () => loaded(image)
    image.src = src
    return () => {
      image.onload = null
    }
  }, [src])
  useEffect(() => {
    if (!w || !h || !img) return
    // WKWebView throttles animation frames for inactive windows. Paint the
    // first image immediately so the chart is ready before the first play.
    const draw = () => {
      const canvas = ref.current
      if (!canvas) return
      const dpr = Math.max(1.5, window.devicePixelRatio || 1)
      canvas.width = w * dpr
      canvas.height = h * dpr
      const ctx = canvas.getContext('2d', { willReadFrequently: true })!
      if (start < p.duration)
        ctx.drawImage(
          img,
          (start / p.duration) * img.width,
          0,
          (duration / p.duration) * img.width,
          img.height,
          0,
          0,
          canvas.width,
          canvas.height
        )
      const data = ctx.getImageData(0, 0, canvas.width, canvas.height)
      const raw = new Uint8Array(canvas.width * canvas.height)
      for (let i = 0; i < data.data.length; i += 4) {
        const f = (raw[i / 4] = data.data[i])
        const c = LUT[f]
        data.data[i] = c[0]
        data.data[i + 1] = c[1]
        data.data[i + 2] = c[2]
        data.data[i + 3] = 255
      }
      ctx.putImageData(data, 0, 0)
      ctx.scale(dpr, dpr)
      if (!overlay) return
      ctx.lineJoin = 'round'
      ctx.lineCap = 'round'
      for (let i = from; i < to; i++) {
        const xAt = (tick: number) => ((timeAt(p, i, tick) - start) / duration) * w
        p.bars[i].parts.forEach((part, v) => {
          if (!(visible & (1 << v))) return
          let tick = 0
          for (const [k, n] of part.entries()) {
            const x = xAt(tick + (n.shift ?? 0))
            tick += n.d
            const y = ((96 - midi(n.p)) * h) / 60,
              end = xAt(tick + (part[k + 1]?.shift ?? 0))
            if (n.p !== 'R' && end > 0 && x < w) {
              ctx.beginPath()
              let smooth = y
              // Pull the overlay toward the local spectral maximum within one semitone.
              for (let j = Math.max(0, x + 1); j < Math.min(w - 1, end - 1); j += 0.65) {
                const range = Math.max(2, Math.round((dpr * h) / 60))
                let sum = 0,
                  weight = 0
                for (let dy = -range; dy <= range; dy++) {
                  const value =
                    (raw[Math.round(j * dpr) + canvas.width * (Math.round(y * dpr) + dy)] || 0) / 255
                  const a = value ** 10
                  sum += dy * a
                  weight += a
                }
                const actual = y + sum / (weight + 0.0001) / dpr
                smooth = 0.43 * smooth + 0.57 * actual
                ctx.lineTo(j, smooth)
              }
              ctx.strokeStyle = '#0b0d2599'
              ctx.lineWidth = 3.9
              ctx.stroke()
              ctx.strokeStyle = colors[v]
              ctx.lineWidth = 1.95
              ctx.stroke()
            }
          }
        })
      }
      canvas.dataset.painted = 'true'
    }
    if (!ref.current?.dataset.painted || document.hidden) {
      draw()
      return
    }
    const frame = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(frame)
  }, [img, p, start, duration, from, to, w, h, overlay, visible])
  return <canvas ref={ref} style={{ height: h, width: w }} />
})

// Match the checked slice to the next attack of an implicated staff. Handle
// figure changes over held bass notes and respect the performed beat map.
function FindingRegion({
  p,
  flag,
  start,
  span,
  width,
}: {
  p: Project
  flag: Flag
  start: number
  span: number
  width: number
}) {
  const bar = p.bars[flag.bar]
  if (!bar) return null
  let stop = ticks(p)
  for (const voice of flag.voices) {
    let tick = 0
    for (const n of bar.parts[voice] ?? []) {
      if (tick > flag.tick) {
        stop = Math.min(stop, tick + (n.shift ?? 0))
        break
      }
      tick += n.d
    }
  }
  if (flag.voices.includes(3)) {
    for (const tick of [...Object.keys(bar.figures), ...Object.keys(bar.keyboard)].map(Number)) {
      if (tick > flag.tick) stop = Math.min(stop, tick)
    }
  }
  const a = timeAt(p, flag.bar, flag.tick)
  const b = timeAt(p, flag.bar, stop)
  const left = clamp((a - start) / span, 0, 1)
  const right = clamp((b - start) / span, 0, 1)
  if (right <= left) return null
  const pixels = (right - left) * width
  const atBeat = 'Beat ' + beat(flag.tick, p)
  return (
    <div
      role="img"
      aria-label={flag.title + ', bar ' + (flag.bar + 1) + ', ' + atBeat + ', ' + stamp(a) + ' – ' + stamp(b)}
      className={'finding-region w' + flag.weight}
      style={{ top: ruler, left: left * 100 + '%', width: (right - left) * 100 + '%' }}
      data-start={a}
      data-end={b}
    >
      {pixels > atBeat.length * 6.5 + 18 && (
        <span>
          {atBeat}
          {pixels > 160 && ' · ' + flag.title}
        </span>
      )}
    </div>
  )
}

export function Chart({
  p,
  tr,
  overlay,
  visible,
  zoom,
  region = null,
}: {
  p: Project
  tr: Transport
  overlay: boolean
  visible: number
  zoom: number
  region?: Flag | null
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [width, height] = useSize(ref)
  const bars = clamp(Math.round(width / (110 * zoom)), 2, 16)
  const chunk = Math.max(1, Math.floor(bars / 2))
  const first = clamp(
    Math.floor(tr.bar / chunk) * chunk - Math.floor(chunk / 2),
    0,
    Math.max(0, p.bars.length - bars)
  )
  const last = Math.min(p.bars.length, first + bars)
  const naturalStart = first === 0 ? 0 : p.starts[first]
  const naturalEnd = last === p.bars.length ? tr.total : p.starts[last]
  const view = useTimeWindow(
    ref,
    tr,
    { start: naturalStart, span: Math.max(0, naturalEnd - naturalStart) },
    region
  )
  const { start, span, end, cursor } = view
  const from = barAt(p, start + 1e-7),
    to = barAt(p, end - 1e-6) + 1
  const pct = (sec: number) => view.ratio(sec) * 100 + '%'
  const h = Math.max(1, height - ruler)
  const beats = Number(p.meter[0])
  return (
    <div className="chart">
      <div className="pitch-axis">
        {[6, 5, 4, 3, 2].map((n) => (
          <span key={n} style={{ top: ruler + ((7 - n) * h) / 5 - (n === 2 ? 10 : 0) }}>
            C{n}
          </span>
        ))}
      </div>
      <div ref={ref} className="chart-area" aria-label="Spectrogram position" {...view.interactions}>
        <Heat
          p={p}
          start={start}
          duration={span}
          from={from}
          to={to}
          w={width}
          h={h}
          overlay={overlay}
          visible={visible}
        />
        {[1, 2, 3, 4].map((n) => (
          <b key={n} style={{ top: ruler + (n * h) / 5 }} />
        ))}
        {Array.from({ length: to - from }, (_, i) => i + from).map((i) => {
          const sec = p.starts[i]
          const length = p.starts[i + 1] - sec
          const pixels = (width * length) / span
          const remaining = (view.ratio(sec + length) - Math.max(0, view.ratio(sec))) * width
          if (pixels < 5 && i !== tr.bar && i % Math.ceil(40 / pixels) !== 0) return null
          return (
            <div
              key={i}
              className={'chart-bar ' + (tr.bar === i ? 'active' : '')}
              style={{ left: pct(sec), width: (100 * length) / span + '%' }}
            >
              {(remaining > 32 || sec >= start) &&
                (pixels > 38 || i === tr.bar || i % Math.ceil(40 / pixels) === 0) && (
                  <span style={{ left: Math.max(0, -view.ratio(sec) * width) }}>{i + 1}</span>
                )}
              {pixels > 60 &&
                Array.from({ length: beats - 1 }, (_, j) => (
                  <i
                    key={j}
                    style={{
                      left: ((timeAt(p, i, ((j + 1) * ticks(p)) / beats) - sec) * 100) / length + '%',
                    }}
                  />
                ))}
            </div>
          )
        })}
        {region && <FindingRegion p={p} flag={region} start={start} span={span} width={width} />}
        {cursor !== null && (
          <span className="chart-hover" style={{ left: cursor * 100 + '%' }}>
            <span style={{ left: clamp(cursor * width, 46, width - 46) - cursor * width }}>
              {stamp(start + cursor * span)}
            </span>
          </span>
        )}
        <div className="playline" style={{ left: pct(tr.time) }} />
      </div>
      {view.controls('spectrogram')}
    </div>
  )
}
