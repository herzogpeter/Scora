// Exercise review and correction using an isolated study and a fully mocked Codex boundary.
import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const base = process.env.URL
assert(base, 'Run via npm run test:ui using an isolated data directory.')
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
const page = await browser.newPage({ viewport: { width: 1350, height: 800 }, serviceWorkers: 'block' })
page.setDefaultTimeout(5000)
const click = (name) => page.getByRole('button', { name, exact: true }).click()
const errors = [],
  requests = [],
  saves = []
let statusChecks = 0
let original
page.on('pageerror', (error) => errors.push(error))
page.on('request', (req) => {
  if (req.method() === 'PUT' && req.url().endsWith('/api/project/study')) saves.push(req.postDataJSON())
})

try {
  await page.route('**/api/ultra/**', async (route) => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    if (path === '/api/ultra/stage' && req.method() === 'POST') return route.continue()
    if (path === '/api/ultra/status' && req.method() === 'GET') {
      statusChecks++
      return route.fulfill({ json: { available: true, audio: true, message: 'Ready for review' } })
    }
    if (path !== '/api/ultra/review' || req.method() !== 'POST') return route.abort()
    requests.push(req)
    if (requests.length === 1)
      return route.fulfill({ status: 503, json: { detail: 'Mock connection failure' } })
    return route.fulfill({
      json: {
        summary: 'Check the written intervals on beat 3.',
        suggestions: [
          {
            rule: 'figures',
            tick: 8,
            advice: 'Check the third and fifth.',
            figure: '5/3',
            part: null,
            pitch: null,
          },
          {
            rule: 'dissonance',
            tick: 0,
            advice: 'Recheck the first soprano pitch.',
            figure: null,
            part: 0,
            pitch: original,
          },
        ],
      },
    })
  })

  await page.goto(base, { waitUntil: 'domcontentloaded' })
  await click('Select bar 9')
  await click('Edit bar')
  await click('Cancel')
  assert.equal(statusChecks, 0)
  await click('GPT review')
  const clip = page.getByRole('checkbox', { name: /Include bar audio/i })
  await clip.waitFor()
  assert.equal(await clip.isChecked(), false)
  assert.equal(requests.length, 0)

  const note = page.getByLabel('Soprano note 1', { exact: true })
  original = await note.inputValue()
  const fig = page.getByLabel('Figure at beat 3', { exact: true })
  assert.equal(await fig.inputValue(), '6')
  await note.fill('E5')
  await fig.fill('7')
  await click('Review bar')
  await page.getByText(/Mock connection failure/).waitFor()
  const draft = requests[0].postDataJSON()
  assert.equal(requests[0].headers()['x-scora-review'], '1')
  assert.equal(draft.audio, false)
  assert.equal(draft.index, 8)
  assert.equal(draft.project.bars[8].parts[0][0].p, 'E5')
  assert.equal(draft.project.bars[8].figures[8], '7')
  assert.equal(await fig.inputValue(), '7')

  assert.equal(await note.inputValue(), 'E5')
  await clip.check()
  await click('Review bar')
  await page.getByText('Check the written intervals on beat 3.').waitFor()
  assert.equal(requests[1].postDataJSON().audio, true)
  assert.equal(await fig.inputValue(), '7')
  await page.getByRole('link', { name: /Gasparini/ }).waitFor()
  await click('Stage pitch')
  await page.getByRole('button', { name: 'Unstage pitch', exact: true }).waitFor()
  assert.equal(await note.inputValue(), original)
  await click('Stage figure')
  await page.getByRole('button', { name: 'Unstage figure', exact: true }).waitFor()
  assert.equal(await fig.inputValue(), '5/3')
  assert.equal(saves.length, 0)
  await click('Apply changes')
  await page.waitForFunction(() => document.querySelector('.count').innerText === '5')
  assert.equal(saves[0].bars[8].figures[8], '5/3')
  await click('Undo')
  await page.waitForFunction(() => document.querySelector('.count').innerText === '6')
  assert.equal(saves[1].bars[8].figures[8], '6')
  assert.equal(requests.length, 2)
  assert.deepEqual(errors, [])
  console.log('Mock Ultra bar review OK')
} finally {
  await browser.close()
}
