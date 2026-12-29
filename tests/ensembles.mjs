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
  // Mock both the estimates and the optional model. No Codex requests in this suite.
  const calls = []
  await page.route('**/api/ensemble/review', async (route) => {
    const { score, index } = route.request().postDataJSON()
    calls.push({ score, index, header: route.request().headers()['x-scora-review'] })
    const suggestions = score.bars[index].notes.slice(0, 2).map((n, i) => ({
      id: n.id,
      pitch: 68 + i,
      track: 'v1',
      start: i,
      duration: 0.5,
      reason: 'Fixture edit ' + (i + 1),
    }))
    await route.fulfill({ json: { summary: 'Fixture proposal', suggestions } })
  })
  await page.route(
    '**/api/ensemble/copy/*',
    async (route) => {
      const copy = await (await route.fetch()).json()
      for (const [b, bar] of copy.bars.slice(0, 2).entries()) {
        const first = copy.bars.flatMap((m) => m.notes)[0]
        bar.notes = [0.42, 0.35, 0.65, 0.2].map((confidence, i) => ({
          ...first,
          id: 'mock-' + b + '-' + i,
          track: 'v0',
          pitch: 60 + i,
          start: i,
          duration: 1,
          offset: 0,
          cents: 0,
          tie: false,
          confidence,
          locked: i === 3,
        }))
      }
      await route.fulfill({ json: copy })
    },
    { times: 1 }
  )
  await button('Copy current aria').click()
  await page.locator('.ens-title').waitFor()
  assert.equal(await page.getByLabel('Staff', { exact: true }).locator('option').count(), 4)
  await button('Play recording').click()
  await page.waitForFunction(() => document.querySelector('.ens-audio audio')?.currentTime > 0.1)
  await button('Pause recording').click()
  await tab('Assist').click()
  assert.equal(await page.locator('.ens-assist .ens-entry').count(), 2)
  assert(await button('Send bar for review').isDisabled())
  await button('Next low-confidence note').click()
  await button('Next low-confidence note').click()
  await button('Next low-confidence note').click()
  assert.equal(await page.getByLabel('Bar number').inputValue(), '2')
  await button('Previous low-confidence note').click()
  assert.equal(calls.length, 0)
  await page.getByLabel('Include bar 1 audio and notation').check()
  await button('Send bar for review').click()
  await page.getByText('Fixture proposal').waitFor()
  assert.equal(calls[0].header, '1')
  assert.equal(calls[0].index, 0)
  await page.locator('.ens-diff input').first().check()
  await button('Apply selected (1)').click()
  assert.equal(await page.locator('.ens-assist .ens-entry').count(), 1)
  assert.equal(await page.locator('.ens-diff').count(), 0)
  await button('Undo').click()
  assert.equal(await page.locator('.ens-assist .ens-entry').count(), 2)
  assert.equal(calls.length, 1)
  console.log('Low confidence navigation, mocked opt-in review, selective merge and undo OK')
  await button('Library').click()
  await page.getByLabel('Recording profile').selectOption('solo')
  const source = await page.request.get(process.env.URL + '/api/ensemble/scores')
  const copy = (await source.json()).find((r) => r.tracks === 4)
  const clip = await page.request.get(process.env.URL + '/api/ensemble/media/' + copy.id + '/audio.wav')
  await page
    .getByLabel('Choose ensemble recording')
    .setInputFiles({ name: 'study.wav', mimeType: 'audio/wav', buffer: await clip.body() })
  await page.getByLabel('Tempo · BPM').fill('72')
  await button('Transcribe').click()
  await page.locator('.ens-title').waitFor({ timeout: 30000 })
  assert.equal(await page.getByLabel('Staff', { exact: true }).locator('option').count(), 1)
  assert.deepEqual(errors, [])
  console.log('Ensemble profile, polyphony, independent scoring, save, reload and aria copy OK')
} finally {
  await browser.close()
}
