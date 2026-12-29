// Exercise the player contract without contacting YouTube or loading media.
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
const page = await browser.newPage()
page.setDefaultTimeout(5000)
const errors = []
page.on('pageerror', (e) => errors.push(e))
try {
  await page.route('https://www.youtube.com/iframe_api', (route) =>
    route.fulfill({
      contentType: 'application/javascript',
      body: `window.YT={Player:class{
   constructor(id,o){window.player=this;this.events=o.events;this.pos=0;this.state=5;if(!window.stall)setTimeout(()=>o.events.onReady({target:this}),10)}
   cueVideoById(id,pos){this.id=id;this.pos=pos}
   seekTo(pos){this.pos=pos;if(this.state===5)this.playVideo()}
   getCurrentTime(){return this.pos}
   getPlayerState(){return this.state}
   playVideo(){this.state=1;this.events.onStateChange({target:this,data:1})}
   pauseVideo(){this.state=2;this.events.onStateChange({target:this,data:2})}
   destroy(){if(window.player===this)window.player=null}
   setVolume(v){this.volume=v}
  }};window.onYouTubeIframeAPIReady();`,
    })
  )
  assert(process.env.URL)
  await page.goto(process.env.URL, { waitUntil: 'domcontentloaded' })
  const click = async (name) => page.getByRole('button', { name, exact: true }).click()
  await click('Sync YouTube')
  await page.getByLabel('YouTube URL').fill('https://youtu.be/abcdefghijk')
  await page.getByLabel('Offset (s)').fill('3.25')
  await click('Link to this score')
  await page.waitForFunction(() => window.player?.id === 'abcdefghijk')
  await click('Next bar')
  assert(Math.abs((await page.evaluate(() => window.player.pos)) - ((8 * 240) / 72 + 3.25)) < 0.01)
  assert.equal(await page.evaluate(() => window.player.state), 5, 'Seeking a cued video must keep it paused')
  await click('Play')
  await page.evaluate(() => {
    window.player.state = 3
    window.player.pos = 0
  })
  await page.waitForTimeout(120)
  assert.equal(await page.getByLabel('Bar number').inputValue(), '9')
  await page.evaluate(() => {
    window.player.state = 1
    window.player.pos = 43.7
  })
  await page.waitForFunction(() => document.querySelector('.bar-select input').value === '13')
  await click('Pause')
  await click('YouTube linked')
  await click('Use local audio')
  await page.locator('.youtube').waitFor({ state: 'detached' })
  assert.equal(await page.getByLabel('Bar number').inputValue(), '13')
  const reopen = async () => {
    await click('Source audio')
    await click('YouTube')
    await page.waitForFunction(() => window.player?.id === 'abcdefghijk')
  }
  await reopen()
  await page.evaluate(() => window.player.events.onError({ data: 101 }))
  await page.getByText(/Switched to local audio/).waitFor()
  await page.locator('.youtube').waitFor({ state: 'detached' })
  assert.equal(await page.getByLabel('Bar number').inputValue(), '13')
  await click('Play')
  await page.waitForFunction(() => document.querySelector('audio').currentTime > 40.45)
  await click('Pause')
  await reopen()
  await page.evaluate(() => window.player.events.onAutoplayBlocked())
  await page.getByText(/Video playback was blocked/).waitFor()
  await page.locator('.youtube').waitFor({ state: 'detached' })
  await page.clock.install()
  await reopen()
  await click('Play')
  await page.waitForFunction(() => window.player.state === 1)
  await page.clock.fastForward(12600)
  await page.getByText(/playback stalled/).waitFor()
  await page.locator('.youtube').waitFor({ state: 'detached' })
  await page.evaluate(() => {
    window.stall = true
  })
  await click('Source audio')
  await click('YouTube')
  await page.waitForFunction(() => window.player?.state === 5)
  await page.clock.fastForward(10500)
  await page.getByText(/too long to connect/).waitFor()
  await page.locator('.youtube').waitFor({ state: 'detached' })
  await page.route('https://www.youtube.com/iframe_api', (route) => route.abort())
  await page.reload({ waitUntil: 'domcontentloaded' })
  await click('Source audio')
  await click('YouTube')
  await page.getByText(/Could not reach YouTube/).waitFor()
  await page.locator('.youtube').waitFor({ state: 'detached' })
  await click('YouTube linked')
  await click('Unlink video')
  await page.getByRole('button', { name: 'Sync YouTube', exact: true }).waitFor()
  assert.equal(errors.length, 0)
  console.log('Offline player adapter, buffering and local fallback OK')
} finally {
  await browser.close()
}
