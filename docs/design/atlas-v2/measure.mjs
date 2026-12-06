// rtk node docs/design/atlas-v2/measure.mjs URL OUTPUT_JSON SOURCE_SHA
// Sequential, cold-cache production visits. Exact Three.js counters are collected
// in separate diagnostic visits so patched responses never affect timing medians.
import assert from 'node:assert/strict';
import { readFile, mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import { createHash } from 'node:crypto';
import { chromium } from '@playwright/test';

const base = new URL(process.argv[2] ?? 'http://127.0.0.1:4321/');
const output = path.resolve(process.argv[3] ?? 'docs/design/atlas-v2/baseline/metrics.json');
const sourceCommit = process.argv[4] ?? 'unspecified';
const runs = Number(process.env.MEASURE_RUNS ?? 3);
const viewports = [{ width: 1440, height: 900 }, { width: 390, height: 844 }];
const routes = ['/explore/', '/'];
const profile = {
  network: { downloadMbps: 10, uploadMbps: 1, latencyMs: 40, downloadThroughput: 10_000_000 / 8, uploadThroughput: 1_000_000 / 8 },
  cpuSlowdownMultiplier: 4, coldCache: true, deviceScaleFactor: 1,
  headless: true, reducedMotion: 'no-preference', launchArgs: [],
};
const report = {
  startedAt: new Date().toISOString(), baseUrl: base.href, sourceCommit,
  scriptSha256: createHash('sha256').update(await readFile(new URL(import.meta.url))).digest('hex'),
  environment: { node: process.version, platform: os.platform(), release: os.release(), arch: os.arch(), cpu: os.cpus()[0]?.model, cpuCount: os.cpus().length },
  profile, runsPerRouteAndViewport: runs,
  method: {
    order: 'All primary visits sequential, then all renderer diagnostic visits sequential. Baseline must finish before candidate measurement.',
    visibility: 'requestAnimationFrame observes the first h1 and primary CTA with nonzero bounds, visible CSS, and opacity > 0. Layout visibility and viewport intersection are separate. DCL snapshot is taken before automated mobile scrolling. This is a DOM/layout observation, not pixel recognition or proof of usability.',
    primaryCta: 'Home: .hero-actions a; Atlas: first [data-district-link].',
    mobileScroll: 'Immediately after DOMContentLoaded, scroll the Home preview or Atlas map into view, following SA-05 to trigger the deferred Home preview. Desktop remains at scroll 0.',
    sceneComplete: 'First MutationObserver observation of data-preview-state=ready or data-scene-state=ready. Existing renderers set ready after all overview models load and a successful draw; model Resource Timing entries are also retained.',
    transfers: 'Unmodified production responses only in primary visits. Resource Timing transferSize includes headers; encodedBodySize is transferred body encoding. Decimal Mbps (1 Mbps = 1,000,000 bits/s), unlike SA-05 which used binary throughput.',
    idle: 'Window begins after max(load + 3000 ms, ready + 500 ms). Count GL drawArrays/drawElements/drawArraysInstanced/drawElementsInstanced calls for 2000 ms; these accumulated counts are never presented as per-frame calls.',
    renderer: 'Separate diagnostic visits intercept JS responses only. A unique minified WebGLRenderer assignment sequence installs a setter for render before render is assigned; its wrapper snapshots renderer.info.render after each original render. Timing and transfer data from these visits are excluded from primary results.',
    limitations: ['Local headless Chromium uses the available WebGL backend; this is not a physical mobile GPU measurement.', 'Three cold visits per condition describe this local build only.', 'Init-script observers and GL wrappers add common small overhead to both builds.', 'Diagnostic response routing can bypass browser network throttling and alters response sizes; diagnostic timings and transfers are deliberately excluded.'],
  }, results: [], rendererDiagnostics: [],
};
await mkdir(path.dirname(output), { recursive: true });
const browser = await chromium.launch({ headless: true, args: profile.launchArgs });
report.browser = { name: 'Chromium', version: browser.version(), executablePath: chromium.executablePath() };

function installObservers() {
  const evidence = window.__atlasV2Evidence = { draws: [], longTasks: [], imageLoads: [], readyAt: null, htmlAtDcl: null, firstLayoutVisibleAt: null, firstInViewportAt: null, renderFrames: [], renderers: [], webgl: [] };
  const box = element => {
    if (!element) return { present: false, layoutVisible: false, inViewport: false };
    const bounds = element.getBoundingClientRect(), css = getComputedStyle(element);
    const layoutVisible = bounds.width > 0 && bounds.height > 0 && css.display !== 'none' && css.visibility !== 'hidden' && Number(css.opacity) > 0;
    return { present: true, text: element.textContent.trim(), href: element.getAttribute('href'), layoutVisible, inViewport: layoutVisible && bounds.bottom > 0 && bounds.right > 0 && bounds.top < innerHeight && bounds.left < innerWidth, bounds: { x: bounds.x, y: bounds.y, width: bounds.width, height: bounds.height } };
  };
  const snapshot = () => ({ observedAt: performance.now(), heading: box(document.querySelector('h1')), cta: box(document.querySelector('.hero-actions a, [data-district-link]')) });
  const observeVisibility = () => {
    const html = snapshot();
    if (html.heading.layoutVisible && html.cta.layoutVisible && evidence.firstLayoutVisibleAt === null) evidence.firstLayoutVisibleAt = html.observedAt;
    if (html.heading.inViewport && html.cta.inViewport && evidence.firstInViewportAt === null) evidence.firstInViewportAt = html.observedAt;
    if (evidence.htmlAtDcl === null) requestAnimationFrame(observeVisibility);
  };
  requestAnimationFrame(observeVisibility);
  document.addEventListener('DOMContentLoaded', () => { evidence.htmlAtDcl = snapshot(); observeVisibility(); }, { once: true });
  document.addEventListener('load', event => { if (event.target instanceof HTMLImageElement) evidence.imageLoads.push({ currentSrc: event.target.currentSrc, at: performance.now() }); }, true);
  const observeReady = () => {
    if (document.querySelector('[data-preview-state="ready"], [data-observatory][data-scene-state="ready"]') && evidence.readyAt === null) evidence.readyAt = performance.now();
  };
  new MutationObserver(observeReady).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ['data-preview-state', 'data-scene-state'] });
  const seen = new WeakSet();
  for (const prototype of [globalThis.WebGLRenderingContext?.prototype, globalThis.WebGL2RenderingContext?.prototype]) {
    if (!prototype) continue;
    for (const method of ['drawArrays', 'drawElements', 'drawArraysInstanced', 'drawElementsInstanced']) {
      const original = prototype[method];
      if (typeof original !== 'function') continue;
      prototype[method] = function (...args) {
        if (!seen.has(this)) {
          seen.add(this);
          const extension = this.getExtension('WEBGL_debug_renderer_info');
          evidence.webgl.push({ version: this.getParameter(this.VERSION), renderer: this.getParameter(this.RENDERER), vendor: this.getParameter(this.VENDOR), unmaskedRenderer: extension ? this.getParameter(extension.UNMASKED_RENDERER_WEBGL) : null });
        }
        evidence.draws.push(performance.now());
        return original.apply(this, args);
      };
    }
  }
  new PerformanceObserver(list => { for (const entry of list.getEntries()) evidence.longTasks.push({ startTime: entry.startTime, duration: entry.duration }); }).observe({ type: 'longtask', buffered: true });
  const installed = new WeakSet();
  window.__atlasV2InstallRenderer = renderer => {
    if (installed.has(renderer)) return;
    installed.add(renderer);
    const id = evidence.renderers.length + 1;
    evidence.renderers.push({ id, installedAt: performance.now() });
    let wrapped;
    Object.defineProperty(renderer, 'render', {
      configurable: true, enumerable: true, get() { return wrapped; },
      set(original) {
        if (typeof original !== 'function') throw new Error('Expected WebGLRenderer.render function');
        wrapped = function (...args) {
          const result = original.apply(this, args), info = this.info.render;
          evidence.renderFrames.push({ rendererId: id, at: performance.now(), frame: info.frame, calls: info.calls, triangles: info.triangles, points: info.points, lines: info.lines, autoReset: this.info.autoReset });
          return result;
        };
      },
    });
  };
}

async function visit(route, viewport, run, diagnostic = false) {
  const context = await browser.newContext({ viewport, deviceScaleFactor: profile.deviceScaleFactor, reducedMotion: profile.reducedMotion, serviceWorkers: 'block' });
  const page = await context.newPage(), errors = [], failedRequests = [], injections = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('requestfailed', request => failedRequests.push({ url: request.url(), failure: request.failure() }));
  const cdp = await context.newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.clearBrowserCache');
  await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
  await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: profile.network.latencyMs, downloadThroughput: profile.network.downloadThroughput, uploadThroughput: profile.network.uploadThroughput });
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: profile.cpuSlowdownMultiplier });
  await page.addInitScript(installObservers);
  if (diagnostic) await page.route('**/*.js', async route => {
    const response = await route.fetch(), source = await response.text();
    // The adjacent assignments are specific to WebGLRenderer's initGLContext.
    const pattern = /([\w$]+)\.renderLists=([\w$]+),\1\.shadowMap=([\w$]+),\1\.state=([\w$]+),\1\.info=([\w$]+)/g;
    const matches = [...source.matchAll(pattern)];
    assert.ok(matches.length <= 1, 'Multiple WebGLRenderer injection matches in one JS response');
    if (matches.length) {
      assert.equal(injections.length, 0, 'More than one WebGLRenderer response injected');
      const match = matches[0], patched = source.replace(pattern, `${match[1]}.renderLists=${match[2]},${match[1]}.shadowMap=${match[3]},${match[1]}.state=${match[4]},window.__atlasV2InstallRenderer(${match[1]}),${match[1]}.info=${match[5]}`);
      injections.push({ url: route.request().url(), matches: 1, originalBytes: Buffer.byteLength(source), originalSha256: createHash('sha256').update(source).digest('hex') });
      await route.fulfill({ response, body: patched });
    } else await route.fulfill({ response });
  });
  try {
    const startedAt = new Date().toISOString();
    const response = await page.goto(new URL(route, base).href, { waitUntil: 'domcontentloaded', timeout: 60_000 });
    assert.equal(response.status(), 200);
    let mobileScroll = null;
    if (viewport.width === 390) {
      await page.locator('[data-home-preview], .observatory-map').first().scrollIntoViewIfNeeded();
      mobileScroll = await page.evaluate(() => ({ at: performance.now(), scrollY }));
    }
    await page.waitForLoadState('load');
    const readyObserved = await page.waitForFunction(() => window.__atlasV2Evidence.readyAt !== null, null, { timeout: 20_000 }).then(() => true, () => false);
    await page.waitForTimeout(await page.evaluate(() => Math.max(0, Math.max(performance.getEntriesByType('navigation')[0].loadEventEnd + 3_000, (window.__atlasV2Evidence.readyAt ?? 0) + 500) - performance.now())));
    const idleStart = await page.evaluate(() => performance.now());
    await page.waitForTimeout(2_000);
    const metrics = await page.evaluate(idleStart => {
      const e = window.__atlasV2Evidence, nav = performance.getEntriesByType('navigation')[0];
      const resources = performance.getEntriesByType('resource').map(r => ({ name: r.name, initiatorType: r.initiatorType, transferSize: r.transferSize, encodedBodySize: r.encodedBodySize, decodedBodySize: r.decodedBodySize, responseEnd: r.responseEnd }));
      const classify = r => /\.(?:m?js)$/.test(new URL(r.name).pathname) ? 'javascript' : /\.(?:glb|gltf|bin)$/.test(new URL(r.name).pathname) ? 'model' : /\/posters\/|poster/.test(new URL(r.name).pathname) ? 'poster' : null;
      const totals = Object.fromEntries(['javascript', 'model', 'poster'].map(category => { const selected = resources.filter(r => classify(r) === category); return [category, { requestCount: selected.length, transferSize: selected.reduce((n,r) => n + r.transferSize, 0), encodedBodySize: selected.reduce((n,r) => n + r.encodedBodySize, 0), resources: selected }]; }));
      const poster = document.querySelector('[data-home-preview] img, .observatory-map img');
      const host = document.querySelector('[data-home-preview], [data-observatory]');
      return {
        timingsMs: { domContentLoaded: nav.domContentLoadedEventEnd, load: nav.loadEventEnd, firstContentfulPaint: performance.getEntriesByName('first-contentful-paint')[0]?.startTime ?? null, htmlAndCtaLayoutVisible: e.firstLayoutVisibleAt, htmlAndCtaInViewport: e.firstInViewportAt, firstGlDraw: e.draws[0] ?? null, sceneComplete: e.readyAt },
        htmlAtDcl: e.htmlAtDcl,
        poster: poster ? { currentSrc: poster.currentSrc, complete: poster.complete, naturalWidth: poster.naturalWidth, naturalHeight: poster.naturalHeight, renderedWidth: poster.getBoundingClientRect().width, renderedHeight: poster.getBoundingClientRect().height, loadObservedAt: e.imageLoads.find(entry => entry.currentSrc === poster.currentSrc)?.at ?? null, responseEnd: resources.find(r => r.name === poster.currentSrc)?.responseEnd ?? null } : null,
        sceneState: host?.dataset.previewState ?? host?.dataset.sceneState ?? null,
        glDraws: { total: e.draws.length, idleWindowStart: idleStart, idleWindowEnd: performance.now(), idleWindowDuration: performance.now() - idleStart, duringIdleWindow: e.draws.filter(t => t >= idleStart).length },
        rendererFrames: e.renderFrames, renderers: e.renderers, webgl: e.webgl,
        longTasks: { count: e.longTasks.length, totalDuration: e.longTasks.reduce((n,t) => n+t.duration, 0), maxDuration: Math.max(0,...e.longTasks.map(t => t.duration)), entries: e.longTasks },
        resources: totals, overflow: { scrollWidth: document.documentElement.scrollWidth, innerWidth },
      };
    }, idleStart);
    if (diagnostic) {
      assert.equal(injections.length, 1, 'Expected exactly one production WebGLRenderer JS injection');
      assert.equal(metrics.renderers.length, 1, 'Expected one measured WebGLRenderer instance');
      assert.ok(metrics.rendererFrames.length > 0, 'No renderer.info.render snapshots captured');
      assert.ok(metrics.rendererFrames.every(frame => frame.autoReset === true), 'Per-render counters require info.autoReset=true');
      return { route, viewport, startedAt, readyObserved, sceneState: metrics.sceneState, injections, renderers: metrics.renderers, frames: metrics.rendererFrames, glDraws: metrics.glDraws, webgl: metrics.webgl, errors, failedRequests };
    }
    return { route, viewport, run, startedAt, readyObserved, mobileScroll, ...metrics, errors, failedRequests };
  } finally { await context.close(); }
}

try {
  for (const route of routes) for (const viewport of viewports) for (let run = 1; run <= runs; run++) {
    const result = await visit(route, viewport, run);
    report.results.push(result);
    await writeFile(output, JSON.stringify(report, null, 2) + '\n');
    console.log(`${route} ${viewport.width} run ${run}: ready=${result.readyObserved}, ${result.timingsMs.sceneComplete?.toFixed(1)} ms, idle GL=${result.glDraws.duringIdleWindow}`);
  }
  for (const route of routes) for (const viewport of viewports) {
    const result = await visit(route, viewport, 1, true);
    report.rendererDiagnostics.push(result);
    await writeFile(output, JSON.stringify(report, null, 2) + '\n');
    console.log(`${route} ${viewport.width} renderer: ${result.frames.length} renders, last ${result.frames.at(-1).calls} calls / ${result.frames.at(-1).triangles} triangles`);
  }
  report.passed = report.results.every(r => r.readyObserved && r.poster?.complete && r.poster?.naturalWidth > 0 && r.errors.length === 0) && report.rendererDiagnostics.every(r => r.readyObserved && r.errors.length === 0);
  assert.ok(report.passed, 'A visit failed readiness, poster, or browser error checks');
} catch (error) {
  report.passed = false; report.failure = error.stack; process.exitCode = 1;
  console.error(error.stack);
} finally {
  report.finishedAt = new Date().toISOString();
  await writeFile(output, JSON.stringify(report, null, 2) + '\n');
  await browser.close();
}
