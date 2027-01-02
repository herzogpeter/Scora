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
  await page.evaluate(() => {
    window.playerContexts = []
    window.AudioContext = class extends AudioContext {
      constructor(...args) {
        super(...args)
        window.playerContexts.push(this)
      }
    }
  })
  await button('Loop score bar').click()
  await button('Play score').click()
  // Check the playhead wraps on bar one before resuming continuous playback.
  for (const firstHalf of [false, true]) {
    await page.waitForFunction((first) => {
      const line = document.querySelector('line[data-width]')
      if (line?.style.visibility !== 'visible') return false
      const x = line.transform.baseVal.getItem(0).matrix.e
      const middle = 203 + (Number(line.dataset.width) - 247) / 2
      return first ? x < middle : x >= middle
    }, firstHalf)
  }
  assert.equal(await page.getByLabel('Bar number').inputValue(), '1')
  await button('Loop score bar').click()
  await page.waitForFunction(() => document.querySelector('input[aria-label="Bar number"]').value === '2')
  await button('Library').click()
  await page.waitForFunction(
    () => window.playerContexts.length && window.playerContexts.every((c) => c.state === 'closed')
  )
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
  const plan = page.waitForResponse((r) => r.url().endsWith('/ensemble/plan'))
  await button('Solo selected staff').click()
  await button('Loop score bar').click()
  await button('Play score').click()
  assert.ok((await (await plan).json()).events.length)
  await page.waitForFunction(() => {
    const line = document.querySelector('line[data-width]')
    return line?.style.visibility === 'visible' && line.transform.baseVal.getItem(0).matrix.e > 215
  })
  await button('Play recording').click()
  await page.waitForFunction(() => document.querySelector('.ens-audio audio')?.currentTime > 0.1)
  assert(await button('Play score').isVisible())
  await button('Play score').click()
  await button('Play recording').waitFor()
  await button('Stop score').click()
  await button('Solo selected staff').click()
  await button('Loop score bar').click()
  console.log('Ensemble score plan, playhead, solo, loop control and recording handoff OK')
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
  await page.getByLabel('Musical profile').selectOption('orchestra')
  await button('Create score').click()
  const staff = page.getByLabel('Staff', { exact: true })
  await staff.selectOption('db')
  await page.waitForFunction(() => {
    const sheet = document.querySelector('.ens-page')
    const current = document.querySelector('[data-current-staff] rect')
    return (
      sheet.scrollTop > 0 &&
      current.getBoundingClientRect().bottom <= sheet.getBoundingClientRect().bottom + 1
    )
  })
  assert.equal(await staff.locator('option').count(), 15)
  await button('Library').click()
  await page.getByLabel('Recording profile').selectOption('orchestra')
  if (!(await page.locator('.import-roster').evaluate((el) => el.open)))
    await page.locator('.import-roster summary').first().click()
  const source = await page.request.get(process.env.URL + '/api/ensemble/scores')
  const copy = (await source.json()).find((r) => r.tracks === 4)
  const clip = await page.request.get(process.env.URL + '/api/ensemble/media/' + copy.id + '/audio.wav')
  const audio = await clip.body()
  const dataStart = audio.indexOf('data', 36) + 8
  const excerpt = Buffer.from(audio.subarray(0, dataStart + 6 * audio.readUInt32LE(28)))
  excerpt.writeUInt32LE(excerpt.length - 8, 4)
  excerpt.writeUInt32LE(excerpt.length - dataStart, dataStart - 4)
  const chooseAudio = page.getByLabel('Choose ensemble recording')
  await chooseAudio.setInputFiles({ name: 'excerpt.wav', mimeType: 'audio/wav', buffer: excerpt })
  const checks = page.locator('.ens-sections input:checked')
  assert.equal(await checks.count(), 15)
  await button('Clear all').click()
  assert(await button('Transcribe').isDisabled())
  for (const [section, n] of [
    ['Brass', 4],
    ['Woodwinds', 4],
    ['Timpani & harp', 2],
    ['Full orchestra', 15],
    ['Strings', 5],
  ]) {
    await button(section).click()
    assert.equal(await checks.count(), n)
  }
  await page.getByLabel('Flute', { exact: true }).check()
  await page.getByLabel('Violin II', { exact: true }).uncheck()
  await page.getByLabel('Tempo · BPM').fill('72')
  await button('Transcribe').click()
  await page.locator('.ens-title').waitFor({ timeout: 30000 })
  const order = await staff.locator('option').evaluateAll((options) => options.map((option) => option.value))
  assert.deepEqual(order, ['fl', 'vn1', 'va', 'vc', 'db'])
  console.log('Orchestra presets, subset transcription, part order and scroll to staff OK')
  await button('Library').click()
  await page.getByLabel('Recording profile').selectOption('orchestra')
  if (!(await page.locator('.import-roster').evaluate((el) => el.open)))
    await page.locator('.import-roster summary').first().click()
  await button('Clear all').click()
  await page.getByLabel('Cello', { exact: true }).check()
  await page.getByLabel('Violin I', { exact: true }).check()
  await page.getByLabel('Use separate recordings for every selected part').check()
  const attach = (name) =>
    page
      .getByLabel(name + ' recording', { exact: true })
      .setInputFiles({ name: name + '.wav', mimeType: 'audio/wav', buffer: excerpt })
  await attach('Cello')
  assert(await button('Transcribe').isDisabled())
  await chooseAudio.setInputFiles({ name: 'mix.wav', mimeType: 'audio/wav', buffer: excerpt })
  assert(await button('Transcribe').isDisabled())
  await attach('Violin I')
  await page.getByLabel('Tempo · BPM').fill('72')
  const submission = page.waitForRequest((r) => r.url().endsWith('/ensemble/import'))
  await button('Transcribe').click()
  const body = (await submission).postDataBuffer().toString('latin1')
  const names = Array.from(body.matchAll(/name="isolated"; filename="([^"]+)"/g), (m) => m[1])
  assert.deepEqual(names, ['Violin I.wav', 'Cello.wav'])
  await page.locator('.ens-title').waitFor({ timeout: 30000 })
  const sourceSelect = page.getByLabel('Recording source')
  await sourceSelect.selectOption({ label: 'Violin I' })
  assert.equal(await sourceSelect.inputValue(), 'part-vn1.wav')
  await button('Play recording').click()
  await page.waitForFunction(() => document.querySelector('.ens-audio audio').currentTime > 0.25)
  await sourceSelect.selectOption({ label: 'Cello' })
  await page.waitForFunction(() => {
    const a = document.querySelector('.ens-audio audio')
    return a.src.endsWith('/part-vc.wav') && a.currentTime > 0.25 && !a.paused
  })
  await button('Pause recording').click()
  console.log('Aligned orchestral upload, staff order and stem switching OK')
  await button('Library').click()
  await page.getByLabel('Recording profile').selectOption('solo')
  await chooseAudio.setInputFiles({ name: 'study.wav', mimeType: 'audio/wav', buffer: audio })
  await page.getByLabel('Tempo · BPM').fill('72')
  await button('Transcribe').click()
  await page.locator('.ens-title').waitFor({ timeout: 30000 })
  assert.equal(await page.getByLabel('Staff', { exact: true }).locator('option').count(), 1)
  assert.deepEqual(errors, [])
  console.log('Ensemble profile, polyphony, independent scoring, save, reload and aria copy OK')
} finally {
  await browser.close()
}
