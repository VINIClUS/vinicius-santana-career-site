// rtk proxy node docs/design/atlas-v2/lighting-motion/capture.mjs URL OUTPUT_DIR SOURCE_SHA
// Screenshots use the same unmodified production build and browser configuration
// as measure.mjs, without throttling or diagnostic response interception.
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { chromium } from '@playwright/test';

const base = new URL(process.argv[2] ?? 'http://127.0.0.1:4321/');
const output = path.resolve(process.argv[3] ?? 'docs/design/atlas-v2/lighting-motion');
const report = { startedAt: new Date().toISOString(), baseUrl: base.href, sourceCommit: process.argv[4] ?? 'unspecified', method: 'Static pose evidence uses reduced motion so every model stays at authored t=0. Movement is recorded separately in real-time videos and active frame pairs. Unmodified production build; pointer parked outside the map so selection captures exclude transient hover. Real 3D requires ready state and canvas. Explicit View 2D captures preserve the native selected fragment and article. Static Home poster uses JavaScript disabled. Viewport images preserve 1440x900 and 390x844; full-page and panel images provide the complete names and surrounding content.', captures: [] };
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ headless: true, args: [] });
report.browser = { name: 'Chromium', version: browser.version() };

async function loadImages(page) {
  await page.locator('img').evaluateAll(images => images.forEach(image => { image.loading = 'eager'; }));
  await page.waitForFunction(() => [...document.images].every(image => image.complete && image.naturalWidth > 0));
  await page.evaluate(() => document.fonts.ready);
}
async function capture(page, viewport, name, panelSelector, extra = {}) {
  await loadImages(page);
  await page.mouse.move(0, 0);
  const settleView = async () => {
    if (extra.javaScriptEnabled === false) return;
    // Native scrolling can suspend or reactivate demand rendering. Let the
    // observer, requested draw and compositor settle after each scroll.
    await page.evaluate(async () => { for (let i = 0; i < 3; i++) await new Promise(requestAnimationFrame); });
  };
  await settleView();
  const panel = page.locator(panelSelector).first();
  const geometry = await panel.evaluate(element => {
    const bounds = element.getBoundingClientRect();
    const labels = [...element.querySelectorAll('[data-district-link], .observatory-hub, figcaption')].map(label => {
      const box = label.getBoundingClientRect();
      return { text: label.textContent.trim(), x: box.x - bounds.x, y: box.y - bounds.y, width: box.width, height: box.height, insidePanel: box.left >= bounds.left && box.top >= bounds.top && box.right <= bounds.right && box.bottom <= bounds.bottom };
    });
    return { width: bounds.width, height: bounds.height, labels };
  });
  const files = {};
  await page.evaluate(() => scrollTo(0, 0));
  await settleView();
  files.viewport = `${name}-viewport-${viewport.width}x${viewport.height}.png`;
  await page.screenshot({ path: path.join(output, files.viewport) });
  await panel.scrollIntoViewIfNeeded();
  await settleView();
  files.panel = `${name}-panel-${viewport.width}x${viewport.height}.png`;
  await panel.screenshot({ path: path.join(output, files.panel) });
  await settleView();
  files.panelViewport = `${name}-panel-viewport-${viewport.width}x${viewport.height}.png`;
  await page.screenshot({ path: path.join(output, files.panelViewport) });
  // Capture beyond the viewport last: it may disturb a non-preserved WebGL
  // drawing buffer in headless Chromium. The real viewport/panel evidence above
  // is already captured while the scene is visible and settled.
  files.page = `${name}-page-${viewport.width}x${viewport.height}.png`;
  await page.screenshot({ path: path.join(output, files.page), fullPage: true });
  const state = await page.evaluate(() => ({ scrollY, hash: location.hash, scene: document.querySelector('[data-observatory]')?.dataset.sceneState ?? null, preview: document.querySelector('[data-home-preview]')?.dataset.previewState ?? null, canvasCount: document.querySelectorAll('canvas').length, selected: [...document.querySelectorAll('[data-district-detail][data-selected="true"]')].map(element => element.dataset.districtDetail), overflow: { scrollWidth: document.documentElement.scrollWidth, innerWidth }, images: [...document.images].map(image => ({ src: image.currentSrc, complete: image.complete, naturalWidth: image.naturalWidth, naturalHeight: image.naturalHeight })) }));
  assert.ok(state.overflow.scrollWidth <= state.overflow.innerWidth, 'No horizontal page overflow');
  report.captures.push({ name, viewport, files, geometry, state, ...extra });
}
try {
  for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    const context = await browser.newContext({ viewport, deviceScaleFactor: 1, reducedMotion: 'reduce', serviceWorkers: 'block' });
    const page = await context.newPage(), errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(new URL('/explore/', base).href, { waitUntil: 'load' });
    await page.waitForFunction(() => document.querySelector('[data-observatory]')?.dataset.sceneState === 'ready', null, { timeout: 20_000 });
    assert.equal(await page.locator('[data-observatory-canvas]').count(), 1);
    await capture(page, viewport, 'atlas-3d', '.observatory-map');
    await page.locator('[data-district-link="cnesdata"]').click();
    await page.waitForFunction(() => document.querySelector('[data-district-detail="cnesdata"]')?.dataset.selected === 'true');
    await capture(page, viewport, 'atlas-3d-selected-cnesdata', '.observatory-map');
    await page.locator('[data-scene-action="fallback"]').click();
    await page.waitForFunction(() => document.querySelector('[data-observatory]')?.dataset.sceneState === 'fallback');
    assert.equal(await page.locator('[data-observatory-canvas]').count(), 0);
    assert.equal(await page.locator('[data-district-detail="cnesdata"]').getAttribute('data-selected'), 'true');
    await capture(page, viewport, 'atlas-2d-selected-cnesdata', '.observatory-map', { transition: 'Selected CnesData in 3D, then clicked View 2D; fragment and selected article remain.' });
    await page.goto(new URL('/', base).href, { waitUntil: 'load' });
    await page.locator('[data-home-preview]').scrollIntoViewIfNeeded();
    await page.waitForFunction(() => document.querySelector('[data-home-preview]')?.dataset.previewState === 'ready', null, { timeout: 20_000 });
    assert.equal(await page.locator('[data-preview-host] canvas').count(), 1);
    await capture(page, viewport, 'home-3d', '[data-home-preview]');
    assert.deepEqual(errors, []);
    await context.close();
    const staticContext = await browser.newContext({ viewport, deviceScaleFactor: 1, javaScriptEnabled: false, reducedMotion: 'reduce', serviceWorkers: 'block' });
    const staticPage = await staticContext.newPage();
    await staticPage.goto(new URL('/', base).href, { waitUntil: 'load' });
    await capture(staticPage, viewport, 'home-poster', '[data-home-preview]', { javaScriptEnabled: false });
    await staticPage.goto(new URL('/explore/', base).href, { waitUntil: 'load' });
    await capture(staticPage, viewport, 'atlas-2d', '.observatory-map', { javaScriptEnabled: false });
    await staticContext.close();
    console.log(`Captured 2D, 3D, selected fallback and Home at ${viewport.width}x${viewport.height}`);
  }
  report.passed = true;
} catch (error) { report.passed = false; report.failure = error.stack; process.exitCode = 1; console.error(error.stack); }
finally { report.finishedAt = new Date().toISOString(); await writeFile(path.join(output, 'captures.json'), JSON.stringify(report, null, 2) + '\n'); await browser.close(); }
