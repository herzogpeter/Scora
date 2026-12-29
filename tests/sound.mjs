// Render isolated test tones off-screen, without hardware, a server or a downloaded bank.
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { stripTypeScriptTypes } from 'node:module'

const source = await readFile(new URL('../ui/instrumentSound.ts', import.meta.url), 'utf8')
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage()
  await page.addScriptTag({
    content: stripTypeScriptTypes(source).replace('export function sound', 'function sound'),
  })
  const rendered = await page.evaluate(async () => {
    const rate = 44100
    async function tone(family, program, pitch = 69, velocity = 90, technique = '', cents = 0, tuning = 440) {
      const ctx = new OfflineAudioContext(1, rate, rate)
      const note = { track: 't', pitch, velocity, technique, cents, start: 0, end: 0.4 }
      sound(ctx, ctx.destination, note, { family, program }, 0.05, 0.4, tuning)
      const samples = (await ctx.startRendering()).getChannelData(0)
      const rms = (a, b) =>
        Math.sqrt(
          samples.slice(Math.round(rate * a), Math.round(rate * b)).reduce((s, v) => s + v * v, 0) /
            ((b - a) * rate)
        )
      const crossings = (a, b) =>
        samples
          .slice(Math.round(rate * a), Math.round(rate * b))
          .reduce((s, v, i, data) => s + Number(v > 0 && data[i - 1] <= 0), 0) /
        (b - a)
      return {
        rms: rms(0.05, 0.35),
        early: rms(0, 0.04),
        late: rms(0.98, 1),
        tail: rms(0.33, 0.4),
        peak: samples.reduce((a, v) => Math.max(a, Math.abs(v)), 0),
        hz: crossings(0.15, 0.4),
        attackHz: crossings(0.05, 0.09),
      }
    }
    return {
      kick: await tone('drums', 0, 36),
      hat: await tone('drums', 0, 42),
      snare: await tone('drums', 0, 38),
      piano: await tone('piano', 0),
      cembalo: await tone('piano', 6),
      violin: await tone('strings', 40),
      voice: await tone('voice', 52),
      trumpet: await tone('brass', 56),
      bass: await tone('bass', 33, 41),
      synth: await tone('synth', 88),
      guitar: await tone('guitar', 24),
      timpani: await tone('other', 47, 46),
      flute: await tone('woodwind', 73, 69, 90, '', 0, 415),
      raised: await tone('woodwind', 73, 69, 90, '', 50, 415),
      soft: await tone('strings', 40, 69, 40),
      short: await tone('strings', 40, 69, 90, 'staccato'),
    }
  })
  for (const [name, signal] of Object.entries(rendered)) {
    assert.equal(signal.early, 0, name)
    assert.ok(
      signal.peak < 1 && signal.rms > 0.001 && signal.late < 0.0001,
      name + ' ' + JSON.stringify(signal)
    )
  }
  assert.ok(rendered.violin.rms > 2 * rendered.soft.rms)
  assert.ok(rendered.violin.tail > 0.01 && rendered.short.tail === 0)
  assert.ok(rendered.hat.attackHz > rendered.kick.attackHz * 4)
  assert.ok(Math.abs(rendered.flute.hz - 415) < 5)
  assert.ok(Math.abs(rendered.raised.hz - 415 * 2 ** (50 / 1200)) < 5)
  assert.ok(rendered.cembalo.tail < rendered.piano.tail)
  console.log(
    'Offline synthesis passed for ' + Object.keys(rendered).length + ' timbre, tuning and articulation cases.'
  )
} finally {
  await browser.close()
}
