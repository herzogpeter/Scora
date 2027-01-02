// Synthetic eight-bar fixture served from the temporary browser runner.
export async function setupExcerpt(page) {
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
}
