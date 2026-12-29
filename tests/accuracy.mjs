import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { chromium } from 'playwright'

const base = process.env.URL
assert(base, 'Use an isolated study via npm run test:ui')
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
const page = await browser.newPage({ viewport: { width: 1120, height: 730 } })
page.setDefaultTimeout(7000)
const errors = []
page.on('pageerror', (e) => errors.push(e))
const button = (name) => page.getByRole('button', { name, exact: true })
const summary = button('Transcription accuracy and confidence')
const upload = (buffer) =>
  page
    .getByLabel('Reference project JSON')
    .setInputFiles({ name: 'reference.json', mimeType: 'application/json', buffer: Buffer.from(buffer) })
try {
  // The study carries no model scores. Attach two synthetic confidence
  // values in this browser session only, leaving the stored study intact.
  await page.route(
    '**/api/project/study',
    async (route) => {
      const response = await route.fetch()
      const session = await response.json()
      for (const i of [0, 2])
        Object.assign(session.project.bars[i].parts[1][0], { locked: false, confidence: 0.7 })
      await route.fulfill({ response, json: session })
    },
    { times: 1 }
  )
  await page.goto(base)
  await summary.waitFor()
  assert.match(await summary.innerText(), /Unverified/)
  await summary.click()
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    button('Download project JSON').click(),
  ])
  const project = JSON.parse(await readFile(await download.path(), 'utf8'))
  assert.equal(project.id, 'study')
  await upload('not JSON')
  assert(await button('Compare').isDisabled())
  await page.getByRole('checkbox').check()
  await button('Compare').click()
  await page.getByRole('alert').waitFor()
  const reference = structuredClone(project)
  reference.bars[2].parts[1][0].p = reference.bars[2].parts[1][0].p === 'B4' ? 'C4' : 'B4'
  await upload(JSON.stringify(reference))
  assert(await button('Compare').isDisabled())
  await page.getByRole('checkbox').check()
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/accuracy')),
    button('Compare').click(),
  ])
  assert.equal(response.status(), 200)
  const data = await response.json()
  assert.equal(data.exact.matched, data.exact.reference - 1)
  const results = page.getByRole('region', { name: 'Reference agreement' })
  await results.waitFor()
  assert.match(await results.innerText(), /99\.7%/)
  await results.getByText('Confidence calibration').click()
  const calibration = page.getByRole('table', { name: 'Observed agreement by confidence' })
  await calibration.waitFor()
  const bin = calibration.locator('tbody tr').nth(2)
  assert.equal(await bin.locator('td').first().innerText(), '2')
  assert.equal(await bin.locator('td').nth(1).innerText(), '70.0%')
  assert.equal(await bin.locator('td').last().innerText(), '50.0%')
  await results.getByText('Inspect differences').click()
  await results.locator('.accuracy-diff').first().click()
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  assert.equal(await page.getByLabel('Bar number').inputValue(), '3')
  assert.match(await summary.innerText(), /99\.7% F1/)
  await summary.click()
  await button('Remove reference').click()
  await page.keyboard.press('Escape')
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  assert.match(await summary.innerText(), /Unverified/)
  assert.equal(
    (await (await page.request.get(base + '/api/project/study')).json()).project.bars[2].parts[1][0].p,
    project.bars[2].parts[1][0].p
  )
  // The study has no saved separation evidence. Exercise bounded playback
  // with a controlled set of leads and the study's actual local mix.
  let scans = 0
  await page.route('**/api/listen', (route) => {
    assert.equal(route.request().postDataJSON().id, 'study')
    scans++
    return route.fulfill({
      json: {
        available: true,
        findings: Array.from({ length: 13 }, (_, i) => ({
          bar: i + 1,
          tick: 0,
          staff: i === 4 ? 'Violin I' : 'Soprano',
          reason: 'Competing pitches',
          alternative: 'D5',
          seconds: project.starts[i],
          end: project.starts[i] + 0.6,
        })),
      },
    })
  })
  await summary.click()
  await button('Recording evidence').click()
  await button('Show more regions').click()
  const rows = page.locator('.evidence-list li')
  assert.equal(await rows.count(), 13)
  await page.getByLabel('Filter recording evidence').selectOption('Violin I')
  assert.equal(await rows.count(), 1)
  assert.match(await rows.innerText(), /Check D5/)
  await button('Listen').click()
  await button('Stop').waitFor()
  const player = page.getByLabel('Recording excerpt')
  await button('Listen').waitFor()
  const end = await player.evaluate((a) => (a.paused ? a.currentTime : -1))
  assert(end >= project.starts[4] + 0.5 && end < project.starts[4] + 1)
  await button('Listen').click()
  await button('Go to bar').click()
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  assert.equal(await page.getByLabel('Bar number').inputValue(), '5')
  await summary.click()
  await button('Show more regions').waitFor()
  assert.equal(scans, 1)
  await page.unroute('**/api/listen')
  await page.route(
    '**/api/listen',
    (route) => route.fulfill({ status: 422, json: { detail: 'No readable evidence.' } }),
    { times: 1 }
  )
  await button('Rescan').click()
  await page.getByText('No readable evidence.').waitFor()
  await page.route('**/api/listen', (route) => route.fulfill({ json: { available: true, findings: [] } }), {
    times: 1,
  })
  await button('Rescan').click()
  await page.getByText(/No regions flagged/).waitFor()
  const [scan] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/listen')),
    button('Rescan').click(),
  ])
  assert.equal(scan.status(), 200)
  await page.getByText(/Recording evidence is unavailable/).waitFor()
  await button('Done').click()
  assert.match(await summary.innerText(), /Unverified/)
  assert.deepEqual(errors, [])
  console.log('Independent comparison, JSON, validation, listening queue, playback and navigation OK')
} finally {
  await browser.close()
}
