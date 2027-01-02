import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { setupExcerpt } from './passage_fixture.mjs'
const url = process.env.URL
assert(process.env.SCORA_DATA && /^http:\/\/127\.0\.0\.1:\d+$/.test(url))
const browser = await chromium.launch({
  headless: true,
  ...(process.env.PW_EXECUTABLE
    ? { executablePath: process.env.PW_EXECUTABLE }
    : { channel: process.env.PW_CHANNEL || 'chrome' }),
})
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 740 } })
  page.setDefaultTimeout(4300)
  const btn = (name) => page.getByRole('button', { name, exact: true })
  const field = (name) => page.getByLabel(name, { exact: true })
  const consent = page.getByLabel(/Share this passage/)
  const errors = []
  const calls = []
  const screenshot = async (name) => {
    await page.evaluate(() => document.fonts.ready)
    if (process.env.UX) await page.screenshot({ path: process.env.UX + '/' + name + '.png' })
    assert(
      await page.evaluate(() =>
        Array.from(document.querySelectorAll('.ens-aside, .ens-panel, .fix-apply')).every(
          (el) => el.scrollWidth <= el.clientWidth + 1
        )
      )
    )
  }
  page.on('pageerror', (e) => errors.push(e.message))
  await page.route('**/*', (route) => {
    const u = new URL(route.request().url())
    if (u.origin !== url || /\/(review|run|ultra\/status)$/.test(u.pathname)) {
      errors.push('Unexpected connection ' + u.pathname)
      return route.abort()
    }
    return route.continue()
  })
  await setupExcerpt(page)
  await page.route('**/api/ensemble/phrases', (route) => {
    const req = route.request().postDataJSON()
    calls.push(req)
    const note = req.score.bars[0].notes[0]
    const addition = (id, pitch, start) => ({
      bar: 0,
      note: { ...note, pitch, id, start, locked: true, confidence: null },
    })
    return route.fulfill({
      json: {
        summary: 'Two changes to check against the recording.',
        groups: [
          { remove: ['n00'], add: [addition('new1', 69, 0)], reason: 'The melody starts on A.' },
          { remove: ['n01'], add: [], reason: 'The second attack sounds like a resonance.' },
        ],
      },
    })
  })
  await page.goto(url)
  await btn('Ensembles').click()
  await btn('Copy current aria').click()
  await btn('Fix passage').waitFor()
  await screenshot('score')
  await btn('Fix passage').click()
  await field('Through bar').waitFor()
  await screenshot('panel')
  assert(await btn('Review with Astra').isDisabled())
  await field('Through bar').selectOption('2')
  await consent.check()
  await page.getByPlaceholder('Try the oboe', { exact: false }).fill('Check the melody against the bass.')
  assert(!(await consent.isChecked()))
  await page.getByText('Listening options').click()
  await page.getByLabel(/second listen/).check()
  await consent.check()
  await btn('Review with Astra').click()
  await btn('Accept all (2)').waitFor()
  assert.equal(calls[0].count, 2)
  assert.equal(calls[0].verify, true)
  assert.equal(calls[0].instruction, 'Check the melody against the bass.')
  assert.equal(await page.locator('[data-change=added]').count(), 1)
  await screenshot('diff')
  await btn('− Before').click()
  assert.equal(await page.locator('[data-change=removed]').count(), 2)
  await btn('Hear After').click()
  await btn('Stop After').click()
  await btn('Reject').click()
  assert(await btn('Undo').isDisabled())
  await page.locator('.ens-sheet').click({ button: 'right', position: { x: 22, y: 51 } })
  await page.getByRole('menu').waitFor()
  await screenshot('shortcuts')
  await page.getByRole('menuitem', { name: 'Correct instruments' }).click()
  assert.equal(
    await page.getByRole('combobox', { name: 'What should Astra check?', exact: true }).inputValue(),
    'instruments'
  )
  await consent.check()
  await btn('Review with Astra').click()
  await btn('Accept all (2)').click()
  assert.equal(calls[1].focus, 'instruments')
  assert.equal(await page.locator('.ens-sheet [aria-pressed]').count(), 3)
  await btn('Undo').click()
  assert.equal(await page.locator('.ens-sheet [aria-pressed]').count(), 4)
  await btn('Fix passage').focus()
  await page.keyboard.press('Shift+F10')
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Escape')
  assert.equal(await page.getByRole('menu').count(), 0)
  await btn('Fix passage').click()
  await field('Through bar').selectOption('3')
  await btn('Protect selection').click()
  await btn('Protect bars 1–3').click()
  const saved = page.waitForResponse((r) => r.request().method() === 'PUT' && r.url().includes('/scores/'))
  await btn('Save').click()
  const savedScore = await (await saved).json()
  assert.deepEqual(
    savedScore.bars.map((b) => !!b.protected),
    [true, true, true, false, false, false, false, false]
  )
  await page.getByText('Saved locally', { exact: true }).waitFor()
  await btn('Library').click()
  await page.locator('.lib-row').first().click()
  await page.getByLabel('Protected bar').waitFor()
  await btn('Next bar').click()
  await btn('Fix passage').click()
  await btn('Manage protection').waitFor()
  assert.equal(await btn('Review with Astra').count(), 0)
  await btn('Manage protection').click()
  await btn('Remove protection').click()
  await btn('Fix passage').click()
  await btn('Review with Astra').waitFor()
  await page.keyboard.press('Escape')
  await btn('Previous bar').click()
  await field('Recording position').click({ modifiers: ['Shift'], position: { x: 180, y: 12 } })
  assert(Number(await field('Through bar').inputValue()) > 1)
  await btn('Retranscribe selection').click()
  await field('Transcription mode').selectOption('studio')
  await screenshot('fresh')
  await page.keyboard.press('Escape')
  await btn('Fix passage').click()
  await btn('Manage protection').waitFor()
  await page.setViewportSize({ width: 900, height: 640 })
  await screenshot('compact')
  assert.equal(calls.length, 2)
  assert.deepEqual(errors, [])
  console.log(
    'Passage menu, consent, instructions, comparison, A/B, reject, accept all, undo, protection, waveform selection and small-screen layout passed.'
  )
} finally {
  await browser.close()
}
