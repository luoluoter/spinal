/** Smoke-test the published paths and the single-file demo. No server or physical devices. */
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { resolve, sep } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright-core'

const dist = resolve('.vitepress/dist')
const base = process.env.DOCS_BASE || '/'
const origin = 'https://spinal.invalid'
const browser = await chromium.launch({ channel: 'chrome' })

try {
  for (const [lang, width] of [['zh', 360], ['en', 390], ['zh', 1280], ['en', 1366]]) {
    const page = await browser.newPage({ viewport: { width, height: 844 }, reducedMotion: 'reduce' })
    page.setDefaultTimeout(8000)
    const issues = []
    page.on('pageerror', err => issues.push(err.message))
    // A mock origin catches accidental requests to a developer's MCP or another website.
    await page.route(/^https?:/, async route => {
      const url = new URL(route.request().url())
      const path = decodeURIComponent(url.pathname.slice(base.length))
      // The movie is packaged later, when Pages receives the signed release.
      if (url.origin === origin && path === 'downloads/Spinal-60s.mp4') return route.fulfill({ status: 204 })
      let file = resolve(dist, path.endsWith('/') || !path ? path + 'index.html' : path)
      if (!file.split(sep).pop().includes('.')) file += '.html'
      if (url.origin === origin && url.pathname.startsWith(base) && file.startsWith(dist + sep)) {
        try {
          await readFile(file)
          return await route.fulfill({ path: file })
        } catch { /* report the missing file below */ }
      }
      issues.push(url.href)
      return route.abort()
    })
    const site = origin + base + (lang === 'en' ? 'en/' : '')
    await page.goto(site)
    const demo = await page.locator('.launch a').getAttribute('href')
    assert.equal(demo, base + 'START.html?lang=' + lang)
    const tag = process.env.SPINAL_RELEASE_TAG
    if (tag) {
      await page.locator('.release-links > button').click()
      await page.locator('.release-links dialog[open]').waitFor()
      await page.keyboard.press('Escape')
      await page.locator('.release-links dialog[open]').waitFor({ state: 'detached' })
      await page.locator('.release-links > a').click()
      await page.locator('.downloads [data-file]').first().waitFor()
      const downloads = await page.locator('.downloads [data-file]').evaluateAll(links => links.map(a => a.href))
      assert.deepEqual(downloads, ['Spinal-Android-arm64.apk', 'Spinal-macOS-universal.dmg', 'Spinal-source.zip']
        .map(file => process.env.SPINAL_INSTALL_SOURCE.replace(/\/$/, '') + '/releases/download/' + tag + '/' + file))
    } else {
      assert.equal(await page.locator('.release-links').count(), 0)
    }
    await page.goto(site + 'guide/scenes')
    const content = page.frameLocator('.scene-guide iframe')
    const expectFit = async loc => {
      assert.equal(await loc.evaluate(el => el.scrollWidth <= el.clientWidth + 1), true, 'Horizontal overflow')
    }
    await content.locator('#advance').waitFor()
    for (const id of ['note', 'agenda', 'pet', 'price']) {
      await content.locator('[data-story="' + id + '"]').click()
      await content.locator('#stories[data-active="' + id + '"]').waitFor()
      await expectFit(content.locator('html'))
      for (let step = 0; step < 3; step++) {
        if (step) await content.locator('#advance').click()
        await page.locator('.scene-next a[href*="scene=' + id + '&step=' + step + '"]').waitFor()
        const shown = await content.locator('#caption').innerText()
        assert.ok(shown.length > 2)
        if (id === 'price' && step === 2) assert.match(shown, /跳过刷新|skipped/)
        assert.match(await content.locator('#status').textContent(), /离线模拟|Offline simulation/)
        assert.ok(await content.locator('#storyScreen').evaluate(canvas =>
          canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data.some(x => x > 0 && x < 255)))
      }
    }
    await expectFit(page.locator('html'))
    await page.goto(pathToFileURL(resolve('../START.html')).href + '?lang=' + lang)
    await page.locator('[data-mood=love]').click()
    assert.match(await page.locator('#status').textContent(), /比心|Love/)
    await page.locator('[data-scene=complex]').click()
    await page.locator('#tilt').click()
    await page.locator('#tone').click()
    await page.locator('#fire').click()
    await page.locator('#fire:enabled').waitFor()
    assert.match(await page.locator('#status').textContent(), /掷出|Rolled/)
    await page.locator('[data-scene=stories]').click()
    await page.locator('[data-story=pet]').click()
    await page.locator('#advance').click()
    assert.match(await page.locator('#caption').textContent(), /24°/)
    await page.reload()
    assert.match(await page.locator('#caption').textContent(), /24°/)
    await page.locator('[data-scene=simple]').click()
    await page.locator('#simple').waitFor()
    assert.deepEqual(issues, [])
    await page.close()
    console.log('Verified', lang, width, 'px · offline demo, embedded gallery and scene links')
  }
} finally {
  await browser.close()
}
