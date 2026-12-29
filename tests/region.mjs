import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const base = process.env.URL
assert(base, 'Run via npm run test:ui with an isolated study.')
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
const page = await browser.newPage({ viewport: { width: 1350, height: 800 } })
const errors = []
page.on('pageerror', (error) => errors.push(error))
page.setDefaultTimeout(5000)
const chart = page.locator('.chart-area')
const region = chart.locator('.finding-region')
const finding = page.locator('.finding-title').nth(1)
const near = (a, b, tolerance = 0.0001) => assert.ok(Math.abs(a - b) < tolerance, a + ' should be near ' + b)

try {
  // Nonuniform beats and a shifted following onset exercise both timing maps.
  let a, b
  await page.route('**/api/project/study', async (route) => {
    const response = await route.fetch()
    const session = await response.json()
    const { bars, starts } = session.project
    bars[8].pulse = [0.18, 0.45, 0.8]
    bars[8].parts[3][3].shift = -0.4
    const duration = starts[9] - starts[8]
    a = starts[8] + duration * 0.45
    b = starts[8] + duration * (0.45 + 0.9 * (0.8 - 0.45))
    await route.fulfill({ response, json: session })
  })
  await page.goto(base)
  await finding.waitFor()
  assert.equal(await region.count(), 0)
  await finding.click()
  await region.waitFor()
  assert.match(await region.getAttribute('aria-label'), /Figure mismatch, bar 9, Beat 3/)
  near(Number(await chart.getAttribute('aria-valuenow')), a)
  near(Number(await region.getAttribute('data-start')), a)
  near(Number(await region.getAttribute('data-end')), b)
  const before = await region.boundingBox()
  await chart.press('=')
  await chart.press('=')
  const after = await region.boundingBox()
  near(after.width, 4 * before.width, 1)
  assert.match(await region.innerText(), /Beat 3/)
  await page.mouse.move(after.x + after.width / 2, after.y + after.height / 2)
  assert(await chart.locator('.chart-hover span').isVisible())
  // The shaded region must not intercept seeking or shift-dragging.
  await page.mouse.click(after.x + after.width / 2, after.y + after.height / 2)
  near(Number(await chart.getAttribute('aria-valuenow')), (a + b) / 2, 0.03)
  await chart.press('ArrowRight')
  assert((await region.boundingBox()).x < after.x)
  await finding.click()
  await region.waitFor({ state: 'detached' })
  assert.deepEqual(errors, [])
  console.log('Finding region, beat alignment, zoom and pan OK')
} finally {
  await browser.close()
}
