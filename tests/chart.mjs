import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const base = process.env.URL
assert(base, 'Run using an isolated test project.')
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
const page = await browser.newPage({ viewport: { width: 1350, height: 800 } })
const errors = []
page.on('pageerror', (error) => errors.push(error))
page.setDefaultTimeout(5000)

const click = (name) => page.getByRole('button', { name, exact: true }).click()
const range = (area) =>
  area.evaluate((el) => {
    const start = Number(el.dataset.start),
      end = Number(el.dataset.end)
    return { start, end, span: end - start, time: Number(el.getAttribute('aria-valuenow')) }
  })
function near(actual, expected, tolerance = 0.0001) {
  assert(Math.abs(actual - expected) < tolerance, actual + ' should be near ' + expected)
}
const chart = page.locator('.chart-area')
const wave = page.locator('.wave')

try {
  // Exercise a non-uniform beat map without persisting changes to the study.
  await page.route('**/api/project/study', async (route) => {
    const response = await route.fetch()
    const session = await response.json()
    session.project.bars[7].pulse = [0.17, 0.48, 0.8]
    await route.fulfill({ response, json: session })
  })
  await page.goto(base)
  await page.locator('.engraving').waitFor()
  await page.evaluate(() => document.fonts.ready)
  const beats = await chart
    .locator('.chart-bar.active i')
    .evaluateAll((marks) => marks.map((mark) => parseFloat(mark.style.left)))
  assert.equal(beats.length, 3)
  for (const [i, n] of [17, 48, 80].entries()) near(beats[i], n)
  const seen = []
  page.on('response', (res) => {
    if (res.request().resourceType() === 'fetch' && res.url().endsWith('audio.wav')) seen.push(res.status())
  })
  for (const [name, area] of [
    ['waveform', wave],
    ['spectrogram', chart],
  ]) {
    const initial = await range(area)
    await area.hover()
    assert.match(
      await area.locator(name === 'waveform' ? 'span' : '.chart-hover span').innerText(),
      /^\d+:\d{2}\.\d{3}$/
    )
    await click('Zoom in ' + name)
    const zoomed = await range(area)
    near(zoomed.span, initial.span / 2)
    near(zoomed.time, initial.time)
    await click('Pan ' + name + ' right')
    const right = await range(area)
    near(right.start, zoomed.start + zoomed.span / 4)
    await area.press('ArrowLeft')
    near((await range(area)).start, zoomed.start)
    await area.press('Shift+ArrowRight')
    near((await range(area)).time, initial.time + 0.01)
    await area.press('Shift+ArrowLeft')
    const box = await area.boundingBox()
    const x = box.x + box.width / 2,
      y = box.y + box.height / 2
    await page.mouse.move(x, y)
    await page.keyboard.down('Shift')
    await page.mouse.down()
    await page.mouse.move(x - box.width * 0.1, y, { steps: 4 })
    await page.mouse.up()
    await page.keyboard.up('Shift')
    const panned = await range(area)
    near(panned.start, zoomed.start + zoomed.span * 0.1, 0.05)
    near(panned.time, initial.time)
    await page.mouse.click(x, y)
    near((await range(area)).time, panned.start + panned.span / 2, 0.05)
    await page.mouse.wheel(0, -260)
    await page.waitForFunction(
      ([selector, span]) => {
        const d = document.querySelector(selector).dataset
        return d.end - d.start < span * 0.51
      },
      [name === 'waveform' ? '.wave' : '.chart-area', panned.span]
    )
    await area.press('=')
    await area.press('=')
    near((await range(area)).span, initial.span / 16)
    if (name === 'waveform') {
      await area.press('=')
      await area.press('=')
      for (let i = 0; !seen.length && i < 25; i++) await page.waitForTimeout(80)
      assert(seen.includes(206), 'The zoomed waveform must load only its visible audio range.')
    }
    await area.press('Home')
    await page.waitForFunction(() => document.querySelector('.wave').getAttribute('aria-valuenow') === '0')
    near((await range(area)).start, 0)
    await area.press('End')
    near((await range(area)).end, 80)
    near((await range(area)).time, 80)
    await area.press('0')
    await click('Select bar 23')
    if (name === 'waveform') near((await range(area)).span, 80)
    await page.locator('.bar-select input').fill('8')
    await page.locator('.bar-select input').press('Enter')
    await page.waitForFunction(() => document.querySelector('.bar-select input').value === '8')
  }
  await click('Side-by-side layout')
  await page.setViewportSize({ width: 980, height: 730 })
  await chart.hover()
  await click('Zoom in spectrogram')
  await chart.press('Home')
  assert((await chart.locator('.chart-bar').first().innerText()) === '1')
  await chart.press('End')
  assert((await chart.locator('.chart-bar').last().innerText()) === '24')
  assert.deepEqual(errors, [])
  console.log('Waveform and spectrogram zoom, pan and follow OK')
} finally {
  await browser.close()
}
