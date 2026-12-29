import { chromium } from 'playwright'
const browser = await chromium.launch({ channel: 'chrome', headless: true })
const page = await browser.newPage()
page.on('pageerror', (e) => console.log('error', e))
page.on('console', (m) => {
  if (['error', 'warning'].includes(m.type())) console.log(m.text())
})
await page.goto(process.env.URL || 'http://127.0.0.1:5173/', { waitUntil: 'domcontentloaded' })
for (const s of process.argv.slice(2)) {
  const [width, height] = s.split('x').map(Number)
  await page.setViewportSize({ width, height })
  await page.waitForTimeout(1100)
  await page.screenshot({ path: '/tmp/score-' + s + '.png' })
}
await browser.close()
