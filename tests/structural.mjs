// Mock the remote reviewer only. Validation, staging, scoring, saving and undo are local.
import assert from 'node:assert/strict'
import { chromium } from 'playwright'
const base = process.env.URL
assert(base && process.env.SCORA_DATA, 'Use the isolated engine via npm run test:ui')
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage({ viewport: { width: 1330, height: 780 } })
  page.setDefaultTimeout(6000)
  const button = (name) => page.getByRole('button', { name, exact: true })
  const click = (name) => button(name).click()
  const errors = [],
    saves = []
  page.on('pageerror', (e) => errors.push(e))
  page.on('request', (r) => {
    if (r.method() === 'PUT') saves.push(r.postDataJSON())
  })
  await page.route('**/api/ultra/status', (route) =>
    route.fulfill({ json: { available: true, audio: true, message: 'Mock' } })
  )
  const note = (pitch) => ({ pitch, duration: 4, tie: false, shift: 0 })
  const suggestion = {
    bar: 1,
    rule: 'dissonance',
    tick: 0,
    advice: 'Verify the attacks at the downbeat.',
    part: null,
    pitch: null,
    figure: null,
  }
  const review = {
    summary: 'Check rhythm and bass.',
    suggestions: [
      { ...suggestion, edit: { duration: 8, lines: [{ part: 2, notes: [note('F4'), note('G4')] }] } },
      { ...suggestion, rule: 'figures', figure: '6', edit: null },
    ],
  }
  await page.route('**/api/ultra/review', (route) => route.fulfill({ json: review }))
  const toggle = async (label, expected) => {
    const [r] = await Promise.all([
      page.waitForResponse((r) => r.url().endsWith('/api/ultra/stage')),
      click(label),
    ])
    if (!r.ok()) assert.fail((await r.text()).slice(0, 350))
    const body = r.request().postDataJSON()
    assert.deepEqual(body.selected, expected)
    assert.equal(body.payload.project.bars[0].parts[2][0].d, 8)
    assert.equal(body.payload.audio, true)
  }
  const save = async (label) => {
    const [res] = await Promise.all([
      page.waitForResponse((r) => r.request().method() === 'PUT'),
      click(label),
    ])
    assert(res.ok())
  }
  await page.goto(base)
  await page.getByLabel('Bar number').fill('1')
  await page.getByLabel('Bar number').press('Enter')
  await click('GPT review')
  await page.getByLabel('Soprano note 1', { exact: true }).fill('E5')
  await page.getByLabel('Include bar audio').check()
  await click('Review bar')
  const diff = page.locator('.structural-change')
  await diff.waitFor()
  assert.match(await diff.innerText(), /F4 × 8/)
  assert.match(await diff.innerText(), /F4 × 4 · G4 × 4/)
  await toggle('Stage edit', [0])
  const second = page.getByLabel('Violin II note 2', { exact: true })
  await button('Unstage edit').waitFor()
  assert.equal(await second.inputValue(), 'G4')
  await toggle('Stage figure', [0, 1])
  await button('Unstage figure').waitFor()
  await toggle('Unstage edit', [1])
  await button('Stage edit').waitFor()
  assert.equal(await second.inputValue(), 'E4')
  await click('Unstage figure')
  assert.equal(await page.getByLabel('Figure at beat 1', { exact: true }).inputValue(), '5/3')
  assert.equal(saves.length, 0)
  await toggle('Stage edit', [0])
  await button('Unstage edit').waitFor()
  await toggle('Stage figure', [0, 1])
  await button('Unstage figure').waitFor()
  await save('Apply changes')
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  const saved = saves[0].bars[0]
  assert(saved.ai_figures)
  assert(saved.parts[0][0].locked && !saved.parts[0][0].ai_edited)
  assert.equal(saved.parts[0][0].p, 'E5')
  review.suggestions[0].edit.lines[0].notes[1] = note('A4')
  assert(saved.parts[2].slice(0, 2).every((n) => n.locked && n.ai_edited))
  await click('GPT review')
  await page.getByLabel('Include bar audio').check()
  await click('Review bar')
  await button('Pinned').waitFor()
  assert(await button('Pinned').isDisabled())
  await second.fill('A4')
  await page.getByLabel('Figure at beat 1', { exact: true }).fill('7')
  assert.equal(await page.locator('.note .ai-origin').count(), 1)
  assert.equal(await page.locator('h3 .ai-origin').count(), 0)
  await click('Cancel')
  await save('Undo')
  assert.equal(saves[1].bars[0].parts[2][0].d, 8)
  assert.equal(saves[1].bars[0].figures[0], '5/3')
  // Add a tied pair in this browser only. Both suggestions are legacy
  // single-pitch edits, but applying just one would break the tie.
  await page.route(
    '**/api/project/study',
    async (route) => {
      const response = await route.fetch()
      const session = await response.json()
      session.project.bars[0].parts[2][1].tie = true
      await route.fulfill({ response, json: session })
    },
    { times: 1 }
  )
  review.suggestions = [8, 12].map((tick) => ({ ...suggestion, tick, part: 2, pitch: 'D4' }))
  await page.reload()
  await page.getByLabel('Bar number').fill('1')
  await page.getByLabel('Bar number').press('Enter')
  await click('GPT review')
  await page.getByLabel('Include bar audio').check()
  await click('Review bar')
  const [rejected] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/ultra/stage')),
    page.getByRole('button', { name: 'Stage pitch', exact: true }).first().click(),
  ])
  assert.equal(rejected.status(), 422)
  await page.getByRole('alert').waitFor()
  assert.equal(await second.inputValue(), 'E4')
  await toggle('Stage all', [0, 1])
  await page.getByRole('button', { name: 'Unstage pitch', exact: true }).first().waitFor()
  assert.equal(await second.inputValue(), 'D4')
  await click('Unstage all')
  assert.equal(await second.inputValue(), 'E4')
  await click('Cancel')
  assert.equal(saves.length, 2)
  assert.deepEqual(errors, [])
  console.log('Structural diff, local validation, selective staging, provenance, pins and undo OK')
} finally {
  await browser.close()
}
