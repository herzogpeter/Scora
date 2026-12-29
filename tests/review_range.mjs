// Two adjacent bars share a beat number. The staged edits must stay on their own bars.
import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const base = process.env.URL
assert(base, 'Run via npm run test:ui using an isolated data directory.')
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
const page = await browser.newPage({ viewport: { width: 1350, height: 800 }, serviceWorkers: 'block' })
page.setDefaultTimeout(5000)
const click = (name) => page.getByRole('button', { name, exact: true }).click()
const errors = []
const reviews = []
const saves = []
const summary = 'Check the two figures at beat 3.'
const suggestion = { rule: 'figures', part: null, pitch: null, tick: 8 }
const mock = {
  summary,
  suggestions: [
    { ...suggestion, bar: 9, figure: '5/3', advice: 'Confirm the fifth in the first measure.' },
    { ...suggestion, bar: 10, figure: '#3', advice: 'Check the accidental in the second measure.' },
    { ...suggestion, bar: 10, tick: 0, figure: '7', advice: 'Leave this proposal unstaged.' },
  ],
}
page.on('pageerror', (e) => errors.push(e))

try {
  // Allow local reads, change validation and study saves. All Codex traffic is simulated.
  await page.route('**/*', async (route) => {
    const req = route.request()
    const { origin, pathname } = new URL(req.url())
    if (origin !== new URL(base).origin) return route.abort()
    if (pathname === '/api/ultra/status' && req.method() === 'GET')
      return route.fulfill({ json: { available: true, audio: true, message: 'Mock review enabled' } })
    if (pathname === '/api/ultra/review' && req.method() === 'POST') {
      reviews.push(req)
      return route.fulfill({ json: mock })
    }
    if (pathname === '/api/ultra/stage' && req.method() === 'POST') return route.continue()
    if (pathname.startsWith('/api/ultra/')) return route.abort()
    if (pathname === '/api/project/study' && req.method() === 'PUT') {
      saves.push(req.postDataJSON())
      return route.continue()
    }
    return req.method() === 'GET' ? route.continue() : route.abort()
  })

  await page.goto(base)
  await click('Select bar 9')
  await click('GPT review')
  const through = page.getByLabel('Review through bar', { exact: true })
  const audio = page.getByLabel('Include bar audio', { exact: true })
  assert.equal(await through.inputValue(), '8')
  await through.selectOption({ value: '9' })
  assert.equal(await audio.isChecked(), false)
  await audio.check()
  assert.equal(reviews.length, 0)
  await click('Review bars')
  await page.getByText(summary, { exact: true }).waitFor()
  assert.equal(reviews.length, 1)
  const req = reviews[0],
    body = req.postDataJSON()
  assert.equal(req.headers()['x-scora-review'], '1')
  assert.deepEqual([body.index, body.last, body.audio], [8, 9, true])
  const original = body.project.bars
  assert.deepEqual([original[8].figures[8], original[9].figures[8]], ['6', '5/#3'])

  const cards = page.locator('.ultra-results article')
  const stage = async (i) => {
    await cards.nth(i).getByRole('button', { name: 'Stage figure', exact: true }).click()
    await cards.nth(i).getByRole('button', { name: 'Unstage figure', exact: true }).waitFor()
  }
  assert.equal(await cards.count(), 3)
  assert.match(await cards.nth(0).innerText(), /Bar 9\b/i)
  assert.match(await cards.nth(1).innerText(), /Bar 10\b/i)
  assert.equal(await cards.nth(0).locator('.ultra-change').innerText(), '6 → 5/3')
  assert.equal(await cards.nth(1).locator('.ultra-change').innerText(), '5/♯3 → ♯3')
  const first = page.getByLabel('Figure at beat 3', { exact: true })
  await stage(1)
  assert.equal(await first.inputValue(), '6')
  await stage(0)
  assert.equal(await first.inputValue(), '5/3')
  assert.equal(saves.length, 0)

  const saveResponse = () =>
    page.waitForResponse(
      (res) => res.url().endsWith('/api/project/study') && res.request().method() === 'PUT'
    )
  const [applied] = await Promise.all([saveResponse(), click('Apply changes')])
  assert(applied.ok())
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  assert.equal(saves.length, 1)
  const expected = original.map((bar) => ({ ...bar.figures }))
  expected[8][8] = '5/3'
  expected[9][8] = '#3'
  assert.deepEqual(
    saves[0].bars.map((bar) => bar.figures),
    expected
  )
  const [undone] = await Promise.all([saveResponse(), click('Undo')])
  assert(undone.ok())
  assert.equal(saves.length, 2)
  assert.deepEqual(saves[1].bars, original)
  assert.equal(reviews.length, 1)
  assert.deepEqual(errors, [])
  console.log('Mock Ultra range review, partial acceptance and grouped undo OK')
} finally {
  await browser.close()
}
