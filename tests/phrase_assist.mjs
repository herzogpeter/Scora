import { chromium } from 'playwright'
import assert from 'node:assert/strict'

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.setDefaultTimeout(7500)
  const button = (name) => page.getByRole('button', { name, exact: true })
  const check = (name) => page.getByLabel(name, { exact: true })
  const edit = (i) => check('Select phrase edit ' + i)
  const consent = page.getByLabel(/Share this phrase/)
  const send = button('Send phrase for review')
  const span = check('Phrase length')
  const calls = []
  let release
  const pending = new Promise((resolve) => {
    release = resolve
  })
  await page.route('**/api/ensemble/copy/*', async (route) => {
    const score = await (await route.fetch()).json()
    const first = score.bars.flatMap((b) => b.notes)[0]
    for (const [i, b] of score.bars.slice(0, 2).entries()) {
      b.notes = [0, 1, 2, 3].map((j) => ({
        ...first,
        id: 'n' + i + j,
        start: j,
        duration: 1,
        track: 'v0',
        pitch: 60 + j,
        offset: 0,
        tie: false,
        lyric: '',
        technique: '',
        cents: 0,
        locked: j === 3,
        confidence: 0.42,
      }))
    }
    await route.fulfill({ json: score })
  })
  // Intercept every phrase request before opening the editor. No external calls.
  await page.route('**/api/ensemble/phrases', async (route) => {
    const { score, index, count } = route.request().postDataJSON()
    calls.push({ index, count, header: route.request().headers()['x-scora-review'], score })
    const add = (bar, id, start, duration) => ({
      bar,
      note: {
        ...score.bars[0].notes[0],
        id,
        track: 'v1',
        pitch: 70,
        start,
        duration,
        voice: 2,
        locked: true,
        confidence: null,
      },
    })
    const groups = [
      { reason: 'Two attacks', remove: ['n00'], add: [add(0, 'split1', 0, 0.5), add(0, 'split2', 0.5, 0.5)] },
      { reason: 'Sustained tone', remove: ['n10', 'n11'], add: [add(1, 'merge', 0, 2)] },
      { reason: 'No attack', remove: ['n01'], add: [] },
      { reason: 'Entry', remove: [], add: [add(1, 'insert', 3, 0.5)] },
    ]
    if (calls.length === 2) groups[0].remove = ['n03']
    if (calls.length === 3) await pending
    await route.fulfill({ json: { summary: 'Check these proposals', groups } })
  })
  await page.goto(process.env.URL)
  await button('Ensembles').click()
  await button('Copy current aria').click()
  await page.getByRole('tab', { name: 'Assist' }).click()
  await send.waitFor()
  assert(await send.isDisabled())
  assert.equal(await span.locator('option').count(), 8)
  await consent.check()
  await span.selectOption('2')
  assert(!(await consent.isChecked()))
  assert.equal(calls.length, 0)
  const ask = async () => {
    await consent.check()
    await send.click()
  }
  await ask()
  await edit(1).waitFor()
  assert.equal(calls[0].header, '1')
  assert.equal(calls[0].index, 0)
  assert.equal(calls[0].count, 2)
  for (const op of ['Split', 'Merge', 'Delete', 'Insert'])
    await page.locator('.ens-phrase .ens-diff span').filter({ hasText: op }).waitFor()
  assert.equal(await page.locator('.ens-phrase del').count(), 4)
  assert.equal(await page.locator('.ens-phrase strong').count(), 4)
  assert.match(await page.locator('.ens-phrase strong').first().textContent(), /Bar 1.*voice 2.*0 \+ 0.5/)
  await edit(1).check()
  await edit(2).check()
  await button('Apply phrase edits (2)').click()
  const low = page.locator('.ens-assist .ens-entry')
  assert.equal(await low.count(), 2)
  assert.equal(await edit(1).count(), 0)
  await button('Next bar').click()
  assert.equal(await low.count(), 1)
  await button('Undo').click()
  assert.equal(await low.count(), 3)
  await button('Previous bar').click()
  assert.equal(await low.count(), 3)
  await ask()
  await page.getByText(/edits do not match/).waitFor()
  assert.equal(await edit(1).count(), 0)
  await ask()
  await button('Cancel phrase review').waitFor()
  await button('Next bar').click()
  release()
  await send.waitFor()
  assert(await send.isDisabled())
  assert.equal(await edit(1).count(), 0)
  assert.equal(calls.length, 3)
  assert.deepEqual(errors, [])
  console.log(
    'Mocked phrase review, consent, structural diffs, selective apply, undo and stale results passed.'
  )
} finally {
  await browser.close()
}
