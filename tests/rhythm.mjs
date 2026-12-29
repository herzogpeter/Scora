import assert from 'node:assert/strict'
import { chromium } from 'playwright'
import { createServer } from 'vite'

const base = process.env.URL
assert(base && process.env.SCORA_DATA, 'Run with the isolated engine via npm run test:ui')
const vite = await createServer({
  configFile: false,
  server: { middlewareMode: true, hmr: false },
  optimizeDeps: { noDiscovery: true },
})
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const { events } = await vite.ssrLoadModule('/ui/transport.ts')
  // A chain crosses into the second bar, then a fresh repeated pitch attacks.
  const bars = [
    {
      parts: [
        [
          { p: 'A4', d: 4, tie: true },
          { p: 'A4', d: 4, tie: true, shift: 0.25 },
        ],
      ],
    },
    {
      parts: [
        [
          { p: 'A4', d: 4 },
          { p: 'A4', d: 4 },
        ],
      ],
    },
  ]
  const performance = [
    [
      [0, 0, 4.25, 69],
      [0, 4.25, 3.75, 69],
    ],
    [
      [0, 0, 4, 69],
      [0, 4, 4, 69],
    ],
  ]
  const queue = events(
    { bars, meter: '2/4', starts: [0, 1, 3] },
    {
      performance,
      keyboard_events: [[[0, 8, 69]], [[0, 8, 69]]],
    }
  )
  assert.deepEqual(
    queue.filter((n) => n.voice === 0).map((n) => [n.start, n.end]),
    [
      [0, 2],
      [2, 3],
    ]
  )
  assert.equal(queue.filter((n) => n.voice === 4).length, 2)
  const page = await browser.newPage({ viewport: { width: 1280, height: 768 } })
  page.setDefaultTimeout(6500)
  const button = (name) => page.getByRole('button', { name, exact: true })
  const click = (name) => button(name).click()
  const choose = (name, i) => page.getByLabel(name).selectOption(String(i))
  const save = async (name) => {
    const [res] = await Promise.all([
      page.waitForResponse((r) => r.request().method() === 'PUT'),
      click(name),
    ])
    if (!res.ok()) assert.fail((await res.text()).slice(0, 200))
    return [res.request().postDataJSON(), await res.json()]
  }
  await page.goto(base)
  await page.getByLabel('Bar number').fill('1')
  await page.getByLabel('Bar number').press('Enter')
  await click('Edit bar')
  await click('Ornaments and timing')
  assert(await button('Tie to next note').isDisabled())
  assert(await button('Make triplet').isDisabled())
  for (const part of ['Soprano', 'Violin I', 'Violin II', 'Basso continuo']) {
    await page.getByLabel(part + ' note 1', { exact: true }).fill('R')
  }
  await page.getByLabel('Figure at beat 1', { exact: true }).fill('')
  await choose('Expression note', 2)
  await click('Make triplet')
  await choose('Expression note', 3)
  assert(await page.getByLabel('Onset offset').isDisabled())
  await click('Remove triplet')
  await choose('Expression note', 2)
  await click('Make triplet')
  await choose('Expression staff', 2)
  await choose('Expression note', 1)
  await click('Tie to next note')
  await click('Remove tie')
  await click('Tie to next note')
  await choose('Pickup padding', 2)
  const [p, r] = await save('Apply changes')
  const b = p.bars[0]
  assert.equal(b.pickup, 2)
  assert(b.parts[2][2].tie)
  assert(b.parts.every((line) => line[0].d === 2 && line[0].p === 'R'))
  const xml = await page.request.post(base + '/api/export/musicxml', { data: p })
  assert(xml.ok())
  assert((await xml.text()).includes('implicit="yes"'))
  assert.deepEqual(
    b.parts[0].slice(3, 6).map((n) => [n.triplet, n.d, n.shift]),
    [
      [1, 1, 0],
      [2, 2, 1 / 3],
      [3, 1, -1 / 3],
    ]
  )
  const firstBar = events(p, r).filter((e) => e.start < p.starts[1])
  assert.equal(firstBar.filter((e) => e.voice === 2).length, 1)
  const attacks = firstBar.filter((e) => e.voice === 0).map((e) => e.start)
  assert.equal(attacks.length, 6)
  assert(Math.abs(attacks[3] - attacks[2] - (attacks[2] - attacks[1])) < 1e-6)
  await page.locator('.triplet-mark').first().waitFor()
  await page.locator('.tie-mark').first().waitFor()
  const [original] = await save('Undo')
  assert.equal(original.bars[0].pickup ?? 0, 0)
  await page.locator('.triplet-mark').first().waitFor({ state: 'detached' })
  await page.locator('.tie-mark').first().waitFor({ state: 'detached' })
  console.log('Triplet timing, pickups, tie engraving and sustained synthesis OK')
} finally {
  await browser.close()
  await vite.close()
}
