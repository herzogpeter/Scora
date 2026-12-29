import { useState, useEffect } from 'react'
import { Download, FileSearch, LoaderCircle } from 'lucide-react'
import { Modal } from './Dialogs'
import { request, send, type Project, type LayoutOptions } from './model'

type Props = {
  p: Project
  save: (next: Project) => Promise<boolean>
  close: () => void
  download: (ext: string, blob?: Blob) => Promise<void>
}
export function Print({ p, save, download, close }: Props) {
  const [settings, update] = useState(p.layout)
  const [breaks, setBreaks] = useState(p.layout.breaks.join(', '))
  const [keyboard, include] = useState(p.print_keyboard)
  const [error, warn] = useState('')
  const [busy, work] = useState(false)
  const [pdf, view] = useState<{ blob: Blob; url: string }>()
  const fixed = p.continuo_style !== 'simple' || p.bars.some((b) => Object.keys(b.keyboard).length > 0)
  useEffect(
    () => () => {
      if (pdf) URL.revokeObjectURL(pdf.url)
    },
    [pdf]
  )
  function clear() {
    view(undefined)
    warn('')
  }
  function draft(): Project | undefined {
    if (!Number.isInteger(settings.staff_size) || settings.staff_size < 12 || settings.staff_size > 24) {
      warn('Choose a whole staff size from 12 to 24 points.')
      return
    }
    const items = breaks.trim()
      ? breaks
          .trim()
          .split(/[,\s]+/)
          .map(Number)
      : []
    if (items.some((n) => !Number.isInteger(n) || n < 1 || n >= p.bars.length)) {
      warn('Breaks must come after a whole bar and before the end of the score.')
      return
    }
    return {
      ...p,
      print_keyboard: keyboard,
      layout: { ...settings, breaks: [...new Set(items)].sort((a, b) => a - b) },
    }
  }
  async function render() {
    const score = draft()
    if (!score) return
    clear()
    work(true)
    try {
      const blob = await (await request('export/pdf', send(score))).blob()
      view({ url: URL.createObjectURL(blob), blob })
    } catch (e) {
      warn((e as Error).message)
    } finally {
      work(false)
    }
  }
  async function apply() {
    const score = draft()
    if (!score) return
    work(true)
    if (await save(score)) close()
    work(false)
  }
  return (
    <Modal title="Page layout & PDF" close={busy ? undefined : close} wide>
      <div className="modal-body fields print-body">
        <fieldset disabled={busy} className="print-options" onChange={clear}>
          <div className="row">
            <label>
              Paper size
              <select
                value={settings.paper}
                onChange={(e) => update({ ...settings, paper: e.target.value as LayoutOptions['paper'] })}
              >
                <option value="a4">A4</option>
                <option value="letter">US Letter</option>
                <option value="a3">A3</option>
              </select>
            </label>
            <label>
              Staff size (pt)
              <input
                type="number"
                min={12}
                max={24}
                value={settings.staff_size}
                onChange={(e) => update({ ...settings, staff_size: +e.target.value })}
              />
            </label>
            <label>
              Bars per system
              <select
                value={settings.system_bars}
                onChange={(e) => update({ ...settings, system_bars: +e.target.value })}
              >
                {Array.from({ length: 13 }, (_, n) => (
                  <option key={n} value={n}>
                    {n || 'Automatic'}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label>
            Additional system breaks after bars
            <input
              type="text"
              value={breaks}
              placeholder="e.g. 4, 8, 12"
              onChange={(e) => setBreaks(e.target.value)}
            />
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={fixed || keyboard}
              disabled={fixed}
              onChange={(e) => include(e.target.checked)}
            />{' '}
            Include harpsichord staff {fixed ? '· required for this realization' : ''}
          </label>
        </fieldset>
        {pdf ? (
          <iframe title="Engraved score preview" src={pdf.url} />
        ) : (
          <p>
            Preview uses LilyPond on this computer. Saving the layout applies it to subsequent LilyPond and
            MusicXML exports.
          </p>
        )}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
      </div>
      <div className="actions">
        <button onClick={close} disabled={busy}>
          Cancel
        </button>
        {pdf ? (
          <button className="outlined" onClick={() => download('pdf', pdf.blob)}>
            <Download />
            Save PDF
          </button>
        ) : (
          <button className="outlined" disabled={busy} onClick={render}>
            {busy ? <LoaderCircle className="spin" /> : <FileSearch />}
            {busy ? 'Rendering…' : 'Preview PDF'}
          </button>
        )}
        <button className="primary" disabled={busy} onClick={apply}>
          Save layout
        </button>
      </div>
    </Modal>
  )
}
