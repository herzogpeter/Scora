import { chromium } from 'playwright'
import assert from 'node:assert/strict'

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
const page = await browser.newPage({ viewport: { width: 1300, height: 820 } })
const errors = []
page.on('pageerror', (e) => errors.push(e.message))
page.setDefaultTimeout(6500)
const button = (name) => page.getByRole('button', { name, exact: true })
const tab = (name) => page.getByRole('tab', { name, exact: true })
try {
  await page.goto(process.env.URL)
  await button('Ensembles').click()
  await page.getByLabel('Musical profile').selectOption('piano')
  await button('Create score').click()
  await button('Add note').click()
  const pitch = page.getByLabel('MIDI pitch', { exact: true })
  for (const value of [63, 65]) {
    await pitch.fill(String(value))
    const committed = page.waitForResponse(
      (r) => r.request().method() === 'PUT' && r.url().includes('/ensemble/scores/')
    )
    await pitch.press('Control+s')
    assert.equal((await (await committed).json()).bars[0].notes[0].pitch, value)
    await page.getByText('Saved locally', { exact: true }).waitFor()
  }
  await button('Chord tone').click()
  await button('Undo').click()
  await button('Redo').click()
  await tab('Review').click()
  const assessment = page.waitForResponse((r) => r.url().endsWith('/ensemble/assess'))
  await page.getByLabel('Analysis profile').selectOption('romantic')
  const measured = await (await assessment).json()
  assert.equal(measured.accuracy, null)
  assert.equal(measured.agreement, null)
  await button('Save').click()
  await page.getByText('Saved locally', { exact: true }).waitFor()
  await button('Library').click()
  await page.locator('.lib-row').first().click()
  await page.locator('.ens-title').waitFor()
  assert.equal(await page.getByLabel('Staff', { exact: true }).locator('option').count(), 2)
  const result = await (await page.request.get(process.env.URL + '/api/ensemble/scores')).json()
  const data = await (await page.request.get(process.env.URL + '/api/ensemble/scores/' + result[0].id)).json()
  assert.equal(data.profile, 'romantic')
  assert.equal(data.bars[0].notes.length, 2)
  await button('Library').click()
  await button('Copy current aria').click()
  await page.locator('.ens-title').waitFor()
  assert.equal(await page.getByLabel('Staff', { exact: true }).locator('option').count(), 4)
  assert.deepEqual(errors, [])
  console.log('Ensemble profile, polyphony, independent scoring, save, reload and aria copy OK')
} finally {
  await browser.close()
}
