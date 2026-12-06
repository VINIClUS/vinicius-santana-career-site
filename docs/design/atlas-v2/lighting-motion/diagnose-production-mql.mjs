// Native media emulation only. Production source/build files remain untouched.
import { chromium } from '@playwright/test';
import { writeFile } from 'node:fs/promises';
const browser = await chromium.launch({ headless: true });
const output = new URL('production-mql-diagnostic.json', import.meta.url);
const report = { startedAt: new Date().toISOString(), browser: browser.version(), method: 'Fresh native no-preference contexts; Pause→Resume→reduce without style/locator polling during the reduced window. Native matchMedia is wrapped only to retain objects and log trusted change events. Renderer-patched variants also retain scene references for read-only transform snapshots.', results: [] };
function install() {
  const evidence = window.__nativeMqlProbe = { queries: [], events: [], draws: [], renders: 0, firstPose: null, scene: null };
  const native = window.matchMedia.bind(window);
  window.matchMedia = query => {
    const result = native(query);
    if (query.includes('prefers-reduced-motion')) {
      const id = evidence.queries.length;
      evidence.queries.push({ id, createdAt: performance.now(), query: result });
      result.addEventListener('change', event => evidence.events.push({ id, at: performance.now(), matches: event.matches, isTrusted: event.isTrusted }));
    }
    return result;
  };
  const clear = WebGL2RenderingContext.prototype.clear;
  WebGL2RenderingContext.prototype.clear = function (...args) {
    evidence.draws.push(performance.now());
    return clear.apply(this, args);
  };
  const pose = scene => {
    const objects = [];
    scene?.traverse(object => {
      if (object.userData.atlasMotion) objects.push({ name: object.name, kind: object.userData.atlasMotion.kind, position: object.position.toArray(), rotation: object.rotation.toArray(), scale: object.scale.toArray() });
    });
    return objects;
  };
  window.__nativeMqlPose = () => pose(evidence.scene);
  window.__nativeMqlInstallRenderer = renderer => {
    let wrapped;
    Object.defineProperty(renderer, 'render', { configurable: true, enumerable: true, get() { return wrapped; }, set(original) {
      wrapped = function (...args) {
        evidence.scene = args[0];
        const current = pose(args[0]);
        if (evidence.firstPose === null && current.length) evidence.firstPose = current;
        evidence.renders++;
        return original.apply(this, args);
      };
    } });
  };
}
async function state(page, readMatches = false) {
  return page.evaluate(readMatches => {
    const evidence = window.__nativeMqlProbe, control = document.querySelector('[data-motion-control]');
    const currentPose = window.__nativeMqlPose();
    return { at: performance.now(), events: evidence.events, queryCount: evidence.queries.length, queries: readMatches ? evidence.queries.map(({ id, query }) => ({ id, matches: query.matches })) : null, control: control ? { text: control.textContent, state: control.dataset.motionState, disabled: control.disabled } : null, draws: evidence.draws.length, renders: evidence.renders, firstPose: evidence.firstPose, currentPose, matchesAuthored: evidence.firstPose ? JSON.stringify(evidence.firstPose) === JSON.stringify(currentPose) : null };
  }, readMatches);
}
try {
  for (const config of [{ name: 'unpatched-unthrottled', patched: false, cpu: 1, network: false }, { name: 'unpatched-profile', patched: false, cpu: 4, network: true }, { name: 'patched-unthrottled', patched: true, cpu: 1, network: false }, { name: 'patched-profile', patched: true, cpu: 4, network: true }]) {
    const context = await browser.newContext({ reducedMotion: 'no-preference', viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
    const page = await context.newPage(), injections = [];
    const cdp = await context.newCDPSession(page);
    await cdp.send('Network.enable');
    await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: config.cpu });
    if (config.network) await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 40, downloadThroughput: 10_000_000 / 8, uploadThroughput: 1_000_000 / 8 });
    await page.addInitScript(install);
    if (config.patched) await page.route('**/*.js', async route => {
      const response = await route.fetch(), source = await response.text();
      const pattern = /([\w$]+)\.renderLists=([\w$]+),\1\.shadowMap=([\w$]+),\1\.state=([\w$]+),\1\.info=([\w$]+)/g;
      const matches = [...source.matchAll(pattern)];
      if (matches.length) {
        const match = matches[0];
        injections.push(route.request().url());
        await route.fulfill({ response, body: source.replace(pattern, `${match[1]}.renderLists=${match[2]},${match[1]}.shadowMap=${match[3]},${match[1]}.state=${match[4]},window.__nativeMqlInstallRenderer(${match[1]}),${match[1]}.info=${match[5]}`) });
      } else await route.fulfill({ response });
    });
    await page.goto('http://127.0.0.1:4324/explore/', { waitUntil: 'domcontentloaded' });
    const visual = page.locator('.observatory-map');
    await visual.scrollIntoViewIfNeeded();
    await page.waitForFunction(() => document.querySelector('[data-observatory]')?.dataset.sceneState === 'ready');
    await page.waitForTimeout(3_000);
    const initial = await state(page);
    await page.getByRole('button', { name: 'Pause motion', exact: true }).click();
    await page.mouse.move(0, 0);
    await visual.scrollIntoViewIfNeeded();
    await page.waitForTimeout(2_500);
    const paused = await state(page);
    await page.getByRole('button', { name: 'Resume motion', exact: true }).click();
    await page.mouse.move(0, 0);
    await visual.scrollIntoViewIfNeeded();
    await page.waitForTimeout(2_500);
    const resumed = await state(page);
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.waitForTimeout(500);
    const reducedStart = await state(page);
    await page.waitForTimeout(2_000);
    const reducedEnd = await state(page, true);
    await page.evaluate(() => getComputedStyle(document.body).color);
    await page.waitForTimeout(250);
    const afterNativeStyleRead = await state(page, true);
    report.results.push({ config, injections, initial, paused, resumed, reducedStart, reducedEnd, afterNativeStyleRead });
    await writeFile(output, JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify({ config, events: reducedEnd.events, reducedStart: reducedStart.control, reducedEnd: reducedEnd.control, reducedDraws: reducedEnd.draws - reducedStart.draws, matchesAuthored: reducedEnd.matchesAuthored, afterStyleRead: afterNativeStyleRead.control }));
    await context.close();
  }
} finally {
  report.finishedAt = new Date().toISOString();
  await writeFile(output, JSON.stringify(report, null, 2) + '\n');
  await browser.close();
}
