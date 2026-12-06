// rtk node docs/design/atlas-v2/lighting-motion/diagnose-mql.mjs
// Native Chromium MediaQueryList experiment only; no synthetic preference events.
import { chromium } from '@playwright/test';
import { writeFile } from 'node:fs/promises';
const output = new URL('mql-diagnostic.json', import.meta.url);
const report = { startedAt: new Date().toISOString(), hypothesis: 'Reading a held MediaQueryList.matches in a timer before change dispatch can update its cached state and suppress the native change event.', results: [] };
const browser = await chromium.launch({ headless: true });
report.browser = browser.version();
try {
  for (const cpu of [1, 4]) for (const mode of ['listener-only', 'timer-matches', 'timer-raf-matches', 'timer-raf-cached']) {
    const context = await browser.newContext({ reducedMotion: 'no-preference', viewport: { width: 390, height: 844 } });
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: cpu });
    await page.setContent('<!doctype html><title>Native MQL diagnostic</title><p>Native preference transition</p>');
    await page.evaluate(mode => {
      const query = matchMedia('(prefers-reduced-motion: reduce)');
      let cached = query.matches, previousRead = cached;
      const state = window.__mqlEvidence = { mode, initial: cached, changes: [], changedReads: [], ticks: 0, scheduleStopped: false };
      query.addEventListener('change', event => {
        cached = event.matches;
        state.changes.push({ at: performance.now(), matches: event.matches, isTrusted: event.isTrusted });
      });
      const enabled = () => {
        if (mode === 'timer-raf-cached') return !cached;
        const value = query.matches;
        if (value !== previousRead) { state.changedReads.push({ at: performance.now(), matches: value }); previousRead = value; }
        return !value;
      };
      const schedule = () => setTimeout(() => {
        state.ticks++;
        if (!enabled()) { state.scheduleStopped = true; return; }
        if (mode === 'timer-matches') schedule();
        else requestAnimationFrame(() => {
          if (!enabled()) { state.scheduleStopped = true; return; }
          schedule();
        });
      }, Math.ceil(1000 / 24));
      if (mode !== 'listener-only') schedule();
      window.__mqlFinalRead = () => query.matches;
    }, mode);
    await page.waitForTimeout(250);
    const reducedAt = await page.evaluate(() => performance.now());
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.waitForTimeout(2_000);
    const result = await page.evaluate(() => ({ ...window.__mqlEvidence, finalMatches: window.__mqlFinalRead(), observedAt: performance.now() }));
    report.results.push({ cpu, reducedAt, ...result });
    await writeFile(output, JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify({ cpu, mode, trustedChanges: result.changes.length, finalMatches: result.finalMatches, changedReads: result.changedReads, ticks: result.ticks, scheduleStopped: result.scheduleStopped }));
    await context.close();
  }
} finally {
  report.finishedAt = new Date().toISOString();
  await writeFile(output, JSON.stringify(report, null, 2) + '\n');
  await browser.close();
}
