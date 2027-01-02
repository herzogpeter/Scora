import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { stripTypeScriptTypes } from 'node:module'
import { chromium } from 'playwright'

const ts = async (filename) =>
  stripTypeScriptTypes(await readFile(new URL('../ui/' + filename + '.ts', import.meta.url), 'utf8'))
const source =
  (await ts('ensembleTypes')) +
  '\n' +
  (await ts('ensembleTiming')).replace(/import.*from '\.\/ensembleTypes'/, '')
const { warp, lengthOf } = await import(
  'data:text/javascript;base64,' + Buffer.from(source).toString('base64')
)
for (const meter of ['4/4', '7/8', '6/8']) {
  const beats = Number(meter.split('/')[0])
  const pulses = Array.from({ length: beats - 1 }, (_, n) => ((n + 1) / beats) ** 1.1)
  for (const swing of [0.5, 0.67, 0.75]) {
    const b = { meter, pulses, swing }
    for (let i = 0; i <= 250; i++) {
      const q = (lengthOf(meter) * i) / 250
      assert(Math.abs(warp(b, warp(b, q), true) - q) < 1e-8)
    }
  }
}
assert.equal(warp({ meter: '4/4', swing: 0.5, pulses: [0.2, 0.48, 0.79] }, 1), 0.8)

// Four seconds of isolated tuning bursts. Import and refit through the real local service.
const rate = 22050
const wav = Buffer.alloc(44 + rate * 8)
wav.write('RIFF')
wav.writeUInt32LE(wav.length - 8, 4)
wav.write('WAVEfmt ', 8)
;[16, 65537, rate, rate * 2, 16 * 65536 + 2].forEach((v, i) => wav.writeUInt32LE(v, 16 + i * 4))
wav.write('data', 36)
wav.writeUInt32LE(wav.length - 44, 40)
for (let i = 0; i < 4 * rate; i++) {
  const t = (i / rate) % 0.5
  const env = Math.max(0, Math.min(1, t * 100, (0.38 - t) * 100))
  wav.writeInt16LE(Math.round(16000 * env * Math.sin(2 * Math.PI * 443 * t)), 44 + 2 * i)
}

assert(
  process.env.SCORA_DATA && /^http:\/\/127\.0\.0\.1:\d+$/.test(process.env.URL),
  'Use an isolated loopback test project.'
)
const browser = await chromium.launch({
  ...(process.env.PW_EXECUTABLE
    ? { executablePath: process.env.PW_EXECUTABLE }
    : { channel: process.env.PW_CHANNEL || 'chrome' }),
  headless: true,
})
try {
  const page = await browser.newPage()
  page.setDefaultTimeout(8000)
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  const button = (name) => page.getByRole('button', { name, exact: true })
  const field = (name) => page.getByLabel(name, { exact: true })
  const pulse = page.getByRole('combobox', { name: 'Written pulse', exact: true })
  async function checkPanel() {
    const clipped = await page
      .locator('.ens-reading:visible,.ens-passage:visible,.ens-tabs')
      .evaluateAll((els) => els.filter((el) => el.scrollWidth > el.clientWidth + 2).map((el) => el.className))
    assert.deepEqual(clipped, [], 'Comparison controls exceed the panel width')
  }
  await page.route('**/*', (route) => {
    const url = new URL(route.request().url())
    if (url.origin === process.env.URL && !/\/(review|phrases)$/.test(url.pathname)) return route.continue()
    errors.push('Unexpected request ' + url.pathname)
    return route.abort()
  })
  await page.goto(process.env.URL)
  await button('Ensembles').click()
  const title = 'Calibration-' + crypto.randomUUID()
  const row = page.locator('.lib-row').filter({ hasText: title })
  await page.getByLabel('Recording profile').selectOption('solo')
  await field('Choose ensemble recording').setInputFiles({
    name: 'Calibration.wav',
    buffer: wav,
    mimeType: 'audio/wav',
  })
  await page.getByPlaceholder('Choose a local file', { exact: true }).fill(title)
  await field('Tempo · BPM').fill('120')
  await page.getByText('Timing, tuning and processing options', { exact: true }).click()
  await field('Estimate tuning near A440').check()
  assert(await field('A4 · Hz').isDisabled())
  await field('Later bar').fill('2')
  assert.equal(await field('Later start · s').evaluate((el) => el.checkValidity()), false)
  await field('Later start · s').fill('2')
  const anchor = await field('Later bar').evaluate((input) => {
    const data = new FormData(input.form)
    return [data.get('later_bar'), data.get('later_time')]
  })
  assert.deepEqual(anchor, ['2', '2'])
  // Use an exact grid for the lossless half-time case. A measured, uneven
  // pulse map can legitimately make this conversion impossible. Disabling
  // attack alignment clears the now-hidden later anchor before import.
  await field('Align to recorded attacks').uncheck()
  assert.equal(await field('Later bar').count(), 0)
  const submit = page.waitForRequest((r) => r.url().endsWith('/ensemble/import'))
  await button('Transcribe').click()
  const body = (await submit).postDataBuffer().toString('latin1')
  for (const [name, value] of [
    ['tuning', 0],
    ['align', false],
    ['later_bar', 0],
    ['later_time', 0],
  ]) {
    const fieldValue = body.split('name="' + name + '"\r\n\r\n')[1]?.split('\r\n')[0]
    assert.equal(fieldValue, String(value), 'Submitted value for ' + name)
  }
  // Listen to one recording interval using the real mix and the scheduled notes.
  await button('Hear Together').waitFor({ timeout: 25000 })
  await checkPanel()
  const played = page.waitForResponse((r) => r.url().includes('/ensemble/excerpt/'))
  await button('Hear Together').click()
  assert((await played).ok())
  await page.waitForFunction(() => {
    const el = document.querySelector('.ens-play-progress div')
    return el && Number(el.style.transform.match(/scaleX\((.*)\)/)?.[1]) > 0.01
  })
  await page.waitForFunction(
    () => document.querySelector('input[aria-label="Recording position"]').valueAsNumber > 0
  )
  await button('Stop Together').click()
  await page.waitForFunction(
    () => document.querySelector('input[aria-label="Recording position"]').valueAsNumber === 0
  )
  await button('Hear Recording → Draft').click()
  await page.locator('.ens-passage strong').filter({ hasText: 'Draft' }).waitFor()
  await button('Stop Recording → Draft').click()
  await button('Hear Draft').click()
  await button('Play recording').click()
  await button('Hear Draft').waitFor()
  await button('Hear Together').click()
  await button('Play recording').waitFor()
  await button('Stop Together').click()
  const scores = await (await page.request.get(process.env.URL + '/api/ensemble/scores')).json()
  const matches = scores.filter((s) => s.title === title)
  assert.equal(matches.length, 1, 'Expected exactly one temporary calibration import')
  const where = process.env.URL + '/api/ensemble/scores/' + matches[0].id
  const original = await (await page.request.get(where)).json()
  await button('Review locally').click()
  const raw = page.waitForResponse((r) => r.url().endsWith('/ensemble/raw-draft'))
  await button('Compare raw detections').click()
  assert((await (await raw).json()).render.events.length > 0)
  await button('Close comparison').click()
  const second = structuredClone(original)
  second.bars[0].notes[0].pitch += 1
  await page.getByText('Independent second draft', { exact: true }).click()
  await field('Compare second draft').setInputFiles({
    name: 'second.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(second)),
  })
  await page.getByText('Second · 1 unmatched', { exact: true }).waitFor()
  await button('Hear Second').click()
  await page.locator('.ens-passage strong').filter({ hasText: 'Second' }).waitFor()
  await button('Stop Second').click()
  await page.getByText('Draft · 1 unmatched', { exact: true }).click()
  await checkPanel()
  await page.getByRole('button', { name: /Inspect in Notes/ }).click()
  assert.equal(Number(await field('MIDI pitch').inputValue()), original.bars[0].notes[0].pitch)
  await page.getByText('Saved locally', { exact: true }).waitFor()
  await button('Review locally').click()
  // Hold one request long enough to exercise user cancellation deterministically.
  let pending
  const held = page.waitForRequest('**/ensemble/listen-again')
  await page.route(
    '**/ensemble/listen-again',
    (route) => {
      pending = route
    },
    { times: 1 }
  )
  await button('Listen again').click()
  await held
  await button('Cancel local review').click()
  assert(pending, 'Comparison request was not held')
  await pending.abort().catch(() => {})
  assert.deepEqual(await (await page.request.get(where)).json(), original)
  const listen = page.waitForResponse((r) => r.url().endsWith('/ensemble/listen-again'))
  await button('Listen again').click()
  assert((await listen).ok())
  await button('Close comparison').click()
  await page.getByRole('tab', { name: 'Rhythm' }).click()
  await pulse.selectOption('double')
  await field('Pickup before downbeat · new quarters').fill('1')
  const reading = page.waitForResponse((r) => r.url().endsWith('/ensemble/reading'))
  await button('Preview reading').click()
  const checked = await reading
  assert(checked.ok(), await checked.text())
  await button('Apply reading').waitFor()
  await page.setViewportSize({ width: 1000, height: 740 })
  await checkPanel()
  await button('Compare notation').click()
  const dialog = page.getByRole('dialog', { name: 'Compare written parts' })
  assert.equal(await dialog.locator('.ens-sheet').count(), 2)
  assert(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 2))
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await page.setViewportSize({ width: 1280, height: 800 })
  await field('Pulse accompaniment').selectOption('click')
  await button('Hear Current → Preview').click()
  await page.locator('.ens-passage strong').filter({ hasText: 'Preview' }).waitFor()
  await button('Stop Current → Preview').click()
  await button('Apply reading').click()
  await page.getByText('Unsaved changes', { exact: true }).waitFor()
  await button('Undo').click()
  await page.getByText('Saved locally', { exact: true }).waitFor()
  await page.getByText('Refit recording grid').click()
  const clocks = page.waitForResponse((r) => r.url().includes('/ensemble/clocks/'))
  await button('Compare clocks').click()
  const options = await (await clocks).json()
  assert(options.length)
  await page.locator('.ens-regrid button.link').first().click()
  assert.equal(Number(await field('Grid tempo · BPM').inputValue()), options[0].bpm)
  await field('Grid meter').fill('3/4')
  await field('Grid tempo · BPM').fill('90')
  await field('First start · s').fill('0')
  await field('Align to recorded attacks').uncheck()
  const submitted = page.waitForResponse((r) => r.url().endsWith('/ensemble/regrid'))
  await button('Rebuild beat grid').click()
  const response = await submitted,
    data = await response.json()
  assert.equal(response.status(), 200, JSON.stringify(data.detail))
  const sent = response.request().postDataJSON()
  assert.equal(sent.later_time, 0)
  assert.equal(sent.later_bar, 0)
  assert.equal(sent.align, false)
  assert(sent.score.captured)
  assert.equal(data.bars[0].meter, '3/4')
  assert.equal(data.bars[0].bpm, 90)
  await page.getByText(/Beat grid updated/).waitFor()
  await button('Undo').click()
  await page.waitForFunction(() => document.querySelector('.ens-regrid input[type=text]').value === '4/4')
  await page.getByText('Saved locally', { exact: true }).waitFor()
  await pulse.selectOption('half')
  await button('Preview reading').click()
  await button('Apply reading').click()
  async function save() {
    const response = page.waitForResponse((r) => r.url() === where && r.request().method() === 'PUT')
    await button('Save').click()
    const result = await response
    assert(result.ok(), await result.text())
    await page.getByText('Saved locally', { exact: true }).waitFor()
    return result.json()
  }
  const half = await save()
  assert.equal(half.bars.length, 1)
  await button('Library').click()
  await row.click()
  await page.getByRole('tab', { name: 'Rhythm' }).click()
  await page.getByText('Compare & restore drafts', { exact: true }).click()
  await button('First draft').click()
  await button('Restore this draft').click()
  const restored = await save()
  assert.deepEqual(restored.bars, original.bars)
  assert.deepEqual(restored.tracks, original.tracks)
  await page.getByRole('tab', { name: 'Notes' }).click()
  await page.locator('.ens-event-list .ens-entry').first().click()
  const pitch = field('MIDI pitch')
  const changed = Number(await pitch.inputValue()) + 1
  await pitch.fill(String(changed))
  await pitch.press('Enter')
  const edited = await save()
  assert(edited.bars[0].notes.some((n) => n.pitch === changed && n.locked))
  for (const format of ['json', 'musicxml', 'mid', 'ly']) {
    const download = page.waitForEvent('download')
    await field('Export ensemble').selectOption(format)
    const file = await download
    const bytes = await readFile(await file.path())
    assert(bytes.length > 40)
    if (format === 'json') assert.deepEqual(JSON.parse(bytes).bars, edited.bars)
    if (format === 'mid') assert.equal(bytes.subarray(0, 4).toString(), 'MThd')
    if (format === 'musicxml') assert(bytes.toString().includes('<score-partwise'))
    await file.delete()
  }
  // Deliberately mislabel the first isolated burst on our throwaway take.
  // Neither the proposed edit nor the split depends on decoder accuracy.
  const wrong = structuredClone(edited)
  wrong.tuning = 443
  for (const bar of wrong.bars) bar.notes = []
  wrong.bars[0].notes = [
    { id: 'test-burst', track: wrong.tracks[0].id, pitch: 68, start: 0, duration: 0.625, confidence: 0.4 },
  ]
  await button('Library').click()
  const prepared = await page.request.put(where, { data: wrong })
  assert(prepared.ok(), await prepared.text())
  await row.click()
  await button('Next flag').click()
  assert.equal(await pitch.inputValue(), '68')
  await button('Review locally').click()
  await button('Listen again').click()
  await button('Hear Draft → Preview').click()
  await page.locator('.ens-passage strong').filter({ hasText: 'Preview' }).waitFor()
  await button('Stop Draft → Preview').click()
  await button('Apply & pin this note').click()
  await page.getByText(/Correction pinned/).waitFor()
  await page.getByRole('tab', { name: 'Notes' }).click()
  assert.equal(await pitch.inputValue(), '69')
  assert(await field('Pinned').isChecked())
  await button('Undo').click()
  assert.equal(await pitch.inputValue(), '68')
  await button('Redo').click()
  assert.equal(await pitch.inputValue(), '69')
  await button('Check pulse').click()
  await pulse.selectOption('double')
  await field('Pickup before downbeat · new quarters').fill('1')
  await button('Preview reading').click()
  await button('Apply reading').click()
  await page.getByRole('tab', { name: 'Notes' }).click()
  await page.locator('.ens-event-list .ens-entry').first().click()
  await page.getByLabel(/Edit whole tie/).check()
  await pitch.fill('71')
  await pitch.press('Enter')
  await button('Next bar').click()
  await page.locator('.ens-event-list .ens-entry').first().click()
  assert.equal(await pitch.inputValue(), '71')
  await button('Undo').click()
  assert.equal(await pitch.inputValue(), '69')
  await button('Redo').click()
  const linked = await save()
  const notes = linked.bars.flatMap((b) => b.notes)
  assert.deepEqual(
    notes.map((n) => [n.pitch, n.tie, n.locked]),
    [
      [71, true, true],
      [71, false, true],
    ]
  )
  const final = await page.request.post(process.env.URL + '/api/ensemble/plan', { data: linked })
  const { events } = await final.json()
  assert.deepEqual(
    events.map((e) => [e.pitch, e.start, e.end]),
    [[71, 0, 0.3125]]
  )
  assert.deepEqual(errors, [])
  console.log('Import, A/B, cancellation, review, pulse, regrid, restore, edits, ties and exports passed.')
} finally {
  await browser.close()
}
