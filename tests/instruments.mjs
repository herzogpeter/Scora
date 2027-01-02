import { chromium } from 'playwright'
import assert from 'node:assert/strict'

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage({ viewport: { width: 1100, height: 780 } })
  page.setDefaultTimeout(7000)
  const button = (name) => page.getByRole('button', { name, exact: true })
  const field = (name) => page.getByLabel(name, { exact: true })
  await page.goto(process.env.URL)
  await button('Ensembles').click()
  await page.getByLabel('Recording profile').selectOption('orchestra')
  if (!(await page.locator('.import-roster').evaluate((el) => el.open)))
    await page.locator('.import-roster summary').first().click()
  const selector = field('Instrument model')
  assert.equal(await selector.inputValue(), 'learned')
  await field('Use separate recordings for every selected part').check()
  assert.equal(await selector.count(), 0)
  await field('Use separate recordings for every selected part').uncheck()
  // Use an isolated scratch score and fixed model output to test only editorial behavior.
  const profiles = await (await page.request.get(process.env.URL + '/api/ensemble/profiles')).json()
  const roster = profiles.find((p) => p.id === 'orchestra').tracks
  const created = await page.request.post(process.env.URL + '/api/ensemble/scores', {
    data: {
      title: 'Staff evidence test',
      profile: 'orchestra',
      tracks: roster,
      bars: [{ notes: [{ track: 'fl', pitch: 72, start: 0, duration: 1, confidence: 0.43 }] }],
    },
  })
  assert(created.ok(), await created.text())
  const project = await created.json()
  const submission = []
  await page.route('**/api/ensemble/import', (route) => {
    const body = route.request().postDataBuffer().toString('latin1')
    submission.push(body.match(/name="instrument_model"\r\n\r\n(\w+)/)[1])
    return route.fulfill({ json: { id: 'instrument-test' } })
  })
  await page.route('**/api/ensemble/jobs/instrument-test', (route) => {
    const score = structuredClone(project)
    if (submission.at(-1) === 'learned') {
      score.bars[0].notes[0].alternatives = [
        { track: 'fl', support: 0.12 },
        { track: 'vn1', support: 0.24 },
        { track: 'ob', support: 0.64 },
      ]
    }
    return route.fulfill({ json: { score } })
  })
  for (const model of ['classic', 'learned']) {
    await page.getByLabel('Recording profile').selectOption('orchestra')
    if (!(await page.locator('.import-roster').evaluate((el) => el.open)))
      await page.locator('.import-roster summary').first().click()
    await selector.selectOption(model)
    await field('Choose ensemble recording').setInputFiles({
      name: 'probe.wav',
      mimeType: 'audio/wav',
      buffer: Buffer.from('mock'),
    })
    await button('Transcribe').click()
    await page.locator('.ens-entry').first().click()
    await field('Pinned').waitFor()
    if (model === 'classic') {
      assert.equal(await page.locator('.ens-evidence').count(), 0)
      await button('Library').click()
    }
  }
  assert.deepEqual(submission, ['classic', 'learned'])
  assert.deepEqual(await page.locator('.ens-evidence b').allTextContents(), ['64%', '24%', '12%'])
  assert(await button('Current staff · Flute').isDisabled())
  await button('Move and pin to Oboe').click()
  assert.equal(await field('Staff').inputValue(), 'ob')
  assert(await field('Pinned').isChecked())
  await button('Undo').click()
  assert.equal(await field('Staff').inputValue(), 'fl')
  assert(!(await field('Pinned').isChecked()))
  await button('Redo').click()
  assert.equal(await field('Staff').inputValue(), 'ob')
  console.log('Instrument selector, support ranking, staff reassignment, pinning and undo passed.')
} finally {
  await browser.close()
}
