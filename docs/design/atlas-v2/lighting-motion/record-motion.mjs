// Real production canvas: normal motion, a keyboard pause, then keyboard resume.
// rtk proxy node docs/design/atlas-v2/lighting-motion/record-motion.mjs
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { chromium } from '@playwright/test';

const output = path.resolve('docs/design/atlas-v2/lighting-motion');
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ headless: true });
const report = { startedAt: new Date().toISOString(), browser: browser.version(), method: 'Unmodified local production build; DPR1, no throttling, no reduced-motion preference. Real-time WebM records loading, visible animation, keyboard pause and keyboard resume. Frame pairs are captured two seconds apart with the pointer outside the canvas.', recordings: [] };
try {
  for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    for (const [name, route, panelSelector] of [['atlas', '/explore/', '.observatory-map'], ['home', '/', '[data-home-preview]']]) {
      const context = await browser.newContext({ viewport, deviceScaleFactor: 1, reducedMotion: 'no-preference', recordVideo: { dir: path.join(output, 'video-raw'), size: viewport } });
      const page = await context.newPage(), errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.goto(`http://127.0.0.1:4324${route}`, { waitUntil: 'load' });
      const panel = page.locator(panelSelector).first();
      await panel.scrollIntoViewIfNeeded();
      const pause = page.getByRole('button', { name: 'Pause motion', exact: true });
      await pause.waitFor({ state: 'visible', timeout: 20_000 });
      await page.mouse.move(0, 0);
      await page.waitForTimeout(1000);
      const prefix = `${name}-motion-${viewport.width}x${viewport.height}`;
      const before = await panel.screenshot({ path: path.join(output, `${prefix}-before.png`) });
      await page.waitForTimeout(2000);
      const after = await panel.screenshot({ path: path.join(output, `${prefix}-after.png`) });
      assert.ok(!before.equals(after), `${name}: moving canvas changes its pixels`);
      await pause.focus();
      await page.keyboard.press('Enter');
      await page.getByRole('button', { name: 'Resume motion', exact: true }).waitFor();
      await page.waitForTimeout(2200);
      await page.keyboard.press('Enter');
      await pause.waitFor();
      await page.waitForTimeout(2200);
      assert.deepEqual(errors, []);
      const video = page.video();
      await context.close();
      await video.saveAs(path.join(output, `${prefix}.webm`));
      await video.delete();
      report.recordings.push({ name, viewport, route, video: `${prefix}.webm`, before: `${prefix}-before.png`, after: `${prefix}-after.png`, framePixelsChanged: true, errors });
      console.log(`Recorded ${name} movement/pause/resume at ${viewport.width}x${viewport.height}`);
    }
  }
  report.passed = true;
} catch (error) { report.passed = false; report.failure = error.stack; process.exitCode = 1; console.error(error.stack); }
finally { report.finishedAt = new Date().toISOString(); await writeFile(path.join(output, 'recordings.json'), JSON.stringify(report, null, 2) + '\n'); await browser.close(); }
