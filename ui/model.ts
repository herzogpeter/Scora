import { useLayoutEffect, useState, type RefObject } from 'react'
export const ornaments = ['trill', 'turn', 'mordent', 'appoggiatura'] as const
export type Ornament = (typeof ornaments)[number]
export type Clue = { part: number; index: number; kind: Ornament; count: number; reason: string }
export type Note = {
  ai_edited?: boolean
  tie?: boolean
  triplet?: number
  lyric?: string
  ornament?: Ornament | null
  grace?: string | null
  p: string
  d: number
  shift?: number
  confidence?: number | null
  locked?: boolean
}
export const tied = (a?: Note, b?: Note) => !!a?.tie && a.p !== 'R' && a.p === b?.p
// Triplet eighths occupy a quarter on the integer grid. The shifts put
// the two internal attacks at exactly 4/3 and 8/3 sixteenths.
export const tripletShift = (ordinal = 0) => (ordinal === 2 ? 1 / 3 : ordinal === 3 ? -1 / 3 : 0)
export type Bar = {
  ai_figures?: boolean
  source_measure?: number | null
  pickup?: number
  keyboard: Record<number, string[]>
  pulse?: number[]
  figures_edited?: boolean
  parts: Note[][]
  figures: Record<number, string>
  slurs: number[][]
}
export type LayoutOptions = {
  paper: 'a4' | 'letter' | 'a3'
  staff_size: number
  system_bars: number
  breaks: number[]
}
export type Project = {
  edition?: string
  layout: LayoutOptions
  accepted: string[]
  ignored: string[]
  print_keyboard: boolean
  continuo_style: 'simple' | 'full' | 'sparse' | 'french' | 'italian'
  ornament_style: 'measured' | 'florid' | 'restrained' | 'custom'
  ornament_rate: number
  ornament_lean: number
  id: string
  title: string
  starts: number[]
  duration: number
  bpm: number
  key: string
  meter: string
  tuning: number
  video: string
  offset: number
  model: string
  stems: boolean
  strings?: boolean
  bars: Bar[]
}
export type Rule = {
  category: string
  author: string
  work: string
  locator: string
  url: string
  procedure: string
  weight: number
}
export type Flag = {
  id: string
  severity: 'high' | 'medium' | 'low'
  category: string
  bar: number
  tick: number
  title: string
  voices: number[]
  advice: string
  detail: string
  rule: string
  weight: number
}
export type Report = {
  editorial: string
  dismissed: Flag[]
  ornaments: Clue[][]
  performance: [number, number, number, number][][]
  flags: Flag[]
  rules: Record<string, Rule>
  keyboard_events: [number, number, number][][]
  harmony: [number, number, number[]][][]
  suggestions: Bar['figures'][]
  figure_context?: { tick: number; figure: string; alternatives: string[]; reason: string; kind: string }[][]
  figure_basis?: string
  metrics: Record<string, number | null>
  score: number | null
  fifths: number
}
export type Session = { project: Project; report: Report; peaks: number[] }
export type Library = { items: Pick<Project, 'title' | 'id' | 'duration'>[]; split: boolean }
export const names = ['Soprano', 'Violin I', 'Violin II', 'Basso continuo']
export const colors = ['#6de4dd', '#f9be70', '#bd9bff', '#fc87a8']
export const keys = 'Bb F C G D A E B F# C# G# Eb Ab Db Gb'
  .split(' ')
  .map((n) => n + ' major')
  .filter((n) => n !== 'G# major')
  .concat('C G D A E B F# C# G# D# A# F Bb Eb Ab'.split(' ').map((n) => n + ' minor'))
export const ticks = (p: Project) => (16 * Number(p.meter[0])) / Number(p.meter[2])
export const displayPitch = (v: string) => v.replaceAll('b', '♭').replaceAll('#', '♯').replaceAll('n', '♮')
export const midi = (p: string) =>
  p === 'R'
    ? 0
    : 12 * (+p.at(-1)! + 1) +
      [0, 2, 4, 5, 7, 9, 11]['CDEFGAB'.indexOf(p[0])] +
      (p[1] === 'b' ? -1 : p[1] === '#' ? 1 : 0)
export const degree = (p: string) => 7 * Number(p.at(-1)) + 'CDEFGAB'.indexOf(p[0])
export const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v))
export const barAt = (p: Project, sec: number) =>
  clamp(
    p.starts.findLastIndex((v) => v <= sec),
    0,
    p.bars.length - 1
  )
export function timeAt(p: Project, i: number, tick: number) {
  const points = [0, ...(p.bars[i].pulse ?? []), 1]
  const x = clamp(tick / ticks(p), 0, 1) * (points.length - 1)
  const k = Math.min(Math.floor(x), points.length - 2)
  const fraction = points[k] + (x - k) * (points[k + 1] - points[k])
  return p.starts[i] + fraction * (p.starts[i + 1] - p.starts[i])
}
export function barRatio(p: Project, i: number, t: number) {
  const fraction = clamp((t - p.starts[i]) / (p.starts[i + 1] - p.starts[i]), 0, 1)
  const points = [0, ...(p.bars[i].pulse ?? []), 1]
  const k = Math.min(
    points.findLastIndex((v) => v <= fraction),
    points.length - 2
  )
  return (k + (fraction - points[k]) / (points[k + 1] - points[k])) / (points.length - 1)
}
export const time = (s: number) =>
  [Math.floor(s / 60), Math.floor(s % 60)].map((v) => String(v).padStart(2, '0')).join(':')
export const beat = (tick: number, p: Project) => 1 + tick / (16 / Number(p.meter[2]))
export const media = (p: Project, file: string) => '/api/media/' + p.id + '/' + file
export const position = (x: number, el: Element) =>
  clamp((x - el.getBoundingClientRect().left) / el.getBoundingClientRect().width, 0, 0.999999)
export function useSize(ref: RefObject<HTMLElement | null>) {
  const [size, set] = useState([0, 0])
  useLayoutEffect(() => {
    const ro = new ResizeObserver((entries) =>
      set([entries[0].contentRect.width, entries[0].contentRect.height])
    )
    if (ref.current) ro.observe(ref.current)
    return () => ro.disconnect()
  }, [ref])
  return size
}
export async function request(url: string, options?: RequestInit) {
  const res = await fetch('/api/' + url, options)
  if (!res.ok) {
    const message = (await res.json().catch(() => ({}))).detail
    throw Error(Array.isArray(message) ? message[0].msg : message || 'Cannot reach the Scora engine.')
  }
  return res
}
export async function json<T>(url: string, options?: RequestInit): Promise<T> {
  return (await request(url, options)).json()
}
export const send = (value: unknown, method = 'POST') => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(value),
})
export const videoId = (text: string) => {
  if (!text.trim()) return ''
  try {
    const url = new URL(text.trim()),
      [site, path, id] = [url.hostname.replace(/^(m\.|www\.)/, ''), ...url.pathname.slice(1).split('/')]
    const key =
      site === 'youtu.be'
        ? path
        : ['youtube.com', 'youtube-nocookie.com'].includes(site)
          ? path === 'watch'
            ? url.searchParams.get('v')
            : ['embed', 'live', 'shorts'].includes(path)
              ? id
              : ''
          : ''
    if (key && /^[\w-]{11}$/.test(key)) return key
  } catch {}
  throw Error('Enter a YouTube video URL including its 11-character ID.')
}
