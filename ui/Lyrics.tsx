import { useState } from 'react'
import { ChevronDown, ChevronRight, TextCursorInput } from 'lucide-react'
import { displayPitch, type Bar } from './model'
import './lyrics.css'

export function Lyrics({ bar, change }: { bar: Bar; change: (b: Bar) => void }) {
  const [open, toggle] = useState(false)
  const pitched = bar.parts[0].flatMap((n, i) => (n.p && n.p !== 'R' ? [{ n, i }] : []))
  const filled = pitched.filter(({ n }) => n.lyric?.trim()).length
  function edit(index: number, value: string) {
    const b = structuredClone(bar)
    const note = b.parts[0][index]
    note.lyric = value
    note.locked = true
    change(b)
  }
  return (
    <section className="assign lyrics">
      <button
        type="button"
        className="assign-heading"
        aria-expanded={open}
        aria-label="Lyrics"
        onClick={() => toggle(!open)}
      >
        <TextCursorInput size={15} /> Lyrics
        <small>Soprano{filled ? ' · ' + filled + ' of ' + pitched.length : ''}</small>
        {open ? <ChevronDown className="end" size={16} /> : <ChevronRight className="end" size={16} />}
      </button>
      {open && (
        <div className="assign-body">
          {pitched.length ? (
            <>
              <p>
                Enter one syllable per note. Leave later notes of a melisma blank. Tab moves to the next note.
                Editing text pins its note.
              </p>
              <div className="syllables">
                {pitched.map(({ n, i }) => (
                  <label key={i}>
                    <span>
                      {i + 1} · {displayPitch(n.p)}
                    </span>
                    <input
                      aria-label={'Lyric for soprano note ' + (i + 1)}
                      value={n.lyric ?? ''}
                      maxLength={80}
                      autoComplete="off"
                      placeholder="Syllable"
                      onChange={(e) => edit(i, e.target.value)}
                    />
                  </label>
                ))}
              </div>
            </>
          ) : (
            <p>Add a pitched soprano note to enter lyrics.</p>
          )}
        </div>
      )}
    </section>
  )
}
