import type { PlayedNote, Track } from './ensembleTypes'

type Recording = { id: string; bank: string; root: number; name: string; bytes: ArrayBuffer }
type Zone = Omit<Recording, 'bytes'> & { buffer: AudioBuffer }
const loaded = new Map<string, Zone>()
const bank = (t: Track) => t.family + '/' + t.program
export const zones = (t: Track) =>
  Array.from(loaded.values())
    .filter((z) => z.bank === bank(t))
    .sort((a, b) => a.root - b.root)

async function store<T>(mode: IDBTransactionMode, action: (s: IDBObjectStore) => IDBRequest<T>) {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const op = indexedDB.open('scora-instruments', 1)
    op.onupgradeneeded = () => op.result.createObjectStore('zones', { keyPath: 'id' })
    op.onsuccess = () => resolve(op.result)
    op.onerror = () => reject(op.error)
  })
  try {
    return await new Promise<T>((resolve, reject) => {
      const tx = db.transaction('zones', mode)
      const req = action(tx.objectStore('zones'))
      tx.oncomplete = () => resolve(req.result)
      tx.onabort = () => reject(tx.error)
    })
  } finally {
    db.close()
  }
}

async function decode({ bytes, ...meta }: Recording): Promise<Zone> {
  const ctx = new OfflineAudioContext(1, 1, 44100)
  const buffer = await ctx.decodeAudioData(bytes.slice(0))
  if (buffer.duration > 20 || buffer.duration < 0.025 || buffer.numberOfChannels > 2)
    throw new Error('Choose a mono or stereo sample between 25 ms and 20 seconds.')
  return { ...meta, buffer }
}

let pending: Promise<void> | undefined
export function loadSamples() {
  return (pending ??= (async () => {
    const all: Recording[] = await store('readonly', (s) => s.getAll())
    for (const record of all) {
      try {
        loaded.set(record.id, await decode(record))
      } catch {
        /* Unsupported codecs on this computer fall back to synthesis. */
      }
    }
  })())
}
export async function addSample(t: Track, root: number, file: File) {
  await loadSamples()
  if (!Number.isInteger(root) || root < 0 || root > 127) throw new Error('Set a root from 0 to 127.')
  if (file.size > 8 * 1024 * 1024) throw new Error('Choose a file smaller than 8 MiB.')
  const id = bank(t) + '/' + root
  if (!loaded.has(id) && loaded.size >= 32)
    throw new Error('Remove a sample first. This library holds 32 samples.')
  const record = { id, bank: bank(t), root, name: file.name, bytes: await file.arrayBuffer() }
  const zone = await decode(record)
  await store('readwrite', (s) => s.put(record))
  loaded.set(id, zone)
}
export async function removeSample(id: string) {
  await store('readwrite', (s) => s.delete(id))
  loaded.delete(id)
}

// Record isolated pitches at concert A=440. Drums match their exact kit key only.
export function sample(
  ctx: BaseAudioContext,
  destination: AudioNode,
  note: PlayedNote,
  track: Track,
  when: number,
  duration: number,
  tuning: number
): boolean {
  const drum = track.family === 'drums'
  const zone = zones(track).sort((a, b) => Math.abs(note.pitch - a.root) - Math.abs(note.pitch - b.root))[0]
  if (!zone || Math.abs(note.pitch - zone.root) > (drum ? 0 : 12)) return false
  const src = ctx.createBufferSource()
  src.buffer = zone.buffer
  const rate = drum ? 1 : (tuning / 440) * 2 ** ((note.pitch - zone.root + note.cents / 100) / 12)
  src.playbackRate.value = rate
  const length = Math.min(duration + 0.045, zone.buffer.duration / rate)
  const amp = ctx.createGain()
  const peak = 0.47 * (note.velocity / 127) ** 1.3
  amp.gain.setValueAtTime(0, when)
  amp.gain.linearRampToValueAtTime(peak, when + Math.min(0.002, length / 4))
  amp.gain.setValueAtTime(peak, when + length - Math.min(0.045, length / 3))
  amp.gain.linearRampToValueAtTime(0, when + length)
  src.connect(amp).connect(destination)
  src.start(when)
  src.stop(when + length)
  return true
}
