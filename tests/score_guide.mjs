import assert from 'node:assert/strict'
import { chromium } from 'playwright'

// An intentionally mismatched two-measure calibration score for the built-in study.
const xml = `<score-partwise version="4.0">
<part-list><score-part id="P1"><part-name>Calibration</part-name></score-part></part-list>
<part id="P1">
<measure number="1">
<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
<note><pitch><step>A</step><octave>2</octave></pitch><duration>4</duration><type>whole</type></note>
</measure>
<measure number="2">
<note><pitch><step>A</step><octave>3</octave></pitch><duration>4</duration><type>whole</type></note>
</measure>
</part></score-partwise>`
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.setDefaultTimeout(10000)
  const button = (name) => page.getByRole('button', { name, exact: true })
  const field = (name) => page.getByLabel(name, { exact: true })
  const review = () => page.getByRole('tab', { name: 'Review' }).click()
  await page.goto(process.env.URL)
  await button('Ensembles').click()
  const created = page.waitForResponse('**/api/ensemble/copy/*')
  await button('Copy current aria').click()
  const original = await (await created).json()
  const title = field('Score title')
  await title.fill('Unsaved calibration draft')
  await review()
  await page.locator('.ens-guide summary').click()
  const compare = button('Align and compare')
  assert(await compare.isDisabled())
  await field('Guide score').setInputFiles({
    name: 'guide.musicxml',
    mimeType: 'application/xml',
    buffer: Buffer.from(xml),
  })
  const order = field('Performance order')
  const anchors = field('Timing anchors')
  const error = page.locator('.ens-guide [role="alert"]')
  await order.fill('2-1')
  await compare.click()
  await error.waitFor()
  assert.match(await error.textContent(), /ascending/)
  await order.fill('1-2, 1')
  await anchors.fill('2:0.2, 3:0.1')
  await compare.click()
  await error.waitFor()
  assert.match(await error.textContent(), /increase/)
  await anchors.fill('1:0.1, 2:2.2, 3:4.4')
  await field('Transpose guide · semitones').fill('-2')
  const response = page.waitForResponse('**/api/ensemble/guide')
  await compare.click()
  const r = await response
  assert(r.ok(), await r.text())
  const report = await r.json()
  assert.deepEqual(
    report.aligned.bars.map((b) => b.notes[0].pitch),
    [43, 55, 43]
  )
  assert.deepEqual(
    report.aligned.bars.map((b) => b.start),
    [0.1, 2.2, 4.4]
  )
  assert(report.total > 0)
  const diffs = page.locator('.ens-guide-diff')
  const jump = report.differences.findIndex((d) => d.observed && d.draft_bar > 0)
  assert(jump >= 0)
  while ((await diffs.count()) <= jump) await button('Show more differences').click()
  await diffs.nth(jump).click()
  assert.equal(await field('Bar number').inputValue(), String(report.differences[jump].draft_bar + 1))
  assert.equal(await diffs.nth(jump).getAttribute('aria-pressed'), 'true')
  const saved = page.waitForResponse('**/api/ensemble/guide/copy')
  await button('Save aligned copy').click()
  const copy = await saved
  assert(copy.ok(), await copy.text())
  const data = await copy.json()
  assert.notEqual(data.id, original.id)
  assert(data.audio && data.assisted && !data.captured)
  const status = page.locator('.ens-guide [role="status"]')
  await status.waitFor()
  assert((await status.textContent()).includes(data.title))
  assert.equal(await title.inputValue(), 'Unsaved calibration draft')
  assert(await button('Save').isEnabled())
  const read = await page.request.get(process.env.URL + '/api/ensemble/scores/' + original.id)
  assert.equal((await read.json()).title, original.title)
  await button('Undo').click()
  assert(await button('Save').isDisabled())
  assert.equal(await diffs.count(), 0)
  await button('Library').click()
  await page.locator('.lib-row').filter({ hasText: data.title }).first().click()
  await review()
  await page.locator('.ens-meters').getByText('Reference match', { exact: true }).waitFor()
  await page.getByText(/This copy uses supplied notation/).waitFor()
  assert.deepEqual(errors, [])
  console.log('MusicXML guide, cuts, timing, transposition, navigation and separate assisted copy passed.')
} finally {
  await browser.close()
}
