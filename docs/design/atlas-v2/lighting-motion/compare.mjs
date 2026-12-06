// rtk node docs/design/atlas-v2/lighting-motion/compare.mjs
// Pure analysis of preserved evidence. Does not launch browsers or alter inputs.
import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { isDeepStrictEqual } from 'node:util';

const root = new URL('./', import.meta.url);
const json = async file => JSON.parse(await readFile(new URL(file, root), 'utf8'));
const baseline = await json('baseline/metrics.json'), candidate = await json('candidate/metrics.json');
const baselineInventory = await json('baseline/inventory.json'), candidateInventory = await json('candidate/inventory.json');
const candidateAfter = await json('candidate/inventory-after.json');
const originalInventory = await json('../baseline/inventory.json');
const generation = await json('generation.json');
const performanceDetails = await json('candidate/performance-review.json');
const sourceProvenance = await json('source-provenance.json');
const get = (object, key) => key.split('.').reduce((value, field) => value?.[field], object);
const median = values => { const sorted = [...values].sort((a, b) => a - b); const mid = Math.floor(sorted.length / 2); return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2; };
function stats(values) {
  values = values.filter(value => typeof value === 'number' && Number.isFinite(value));
  return values.length ? { values, count: values.length, minimum: Math.min(...values), median: median(values), maximum: Math.max(...values) } : { values, count: 0, minimum: null, median: null, maximum: null };
}
function compare(before, after) {
  const a = stats(before), b = stats(after), valid = a.median !== null && b.median !== null;
  const delta = valid ? b.median - a.median : null;
  const percentChange = valid && a.median !== 0 ? delta / a.median * 100 : null;
  const candidateRunsOverBaselineMedianBy20Percent = a.median > 0 ? b.values.filter(value => value > a.median * 1.2).length : 0;
  return { baseline: a, candidate: b, medianDelta: delta, medianPercentChange: percentChange, candidateRunsOverBaselineMedianBy20Percent, repeatedOver20Percent: percentChange > 20 && candidateRunsOverBaselineMedianBy20Percent >= 2 };
}
function phases(result) {
  const ready = result.timingsMs.sceneComplete, start = result.glDraws.activeWindowStart, end = result.glDraws.activeWindowEnd;
  const ranges = { startup: [0, ready], readyBeforeActiveWindow: [ready, start], activeWindow: [start, end] };
  const output = {};
  for (const [name, [from, to]] of Object.entries(ranges)) {
    const tasks = result.longTasks.entries.map(task => ({ ...task, overlapMs: Math.max(0, Math.min(task.startTime + task.duration, to) - Math.max(task.startTime, from)) })).filter(task => task.overlapMs > 0);
    const overlapDurationMs = tasks.reduce((sum, task) => sum + task.overlapMs, 0);
    output[name] = { from, to, spanMs: to - from, taskOverlapCount: tasks.length, tasksStartingInPhase: tasks.filter(task => task.startTime >= from && task.startTime < to).length, overlapDurationMs, longTaskOccupiedPercent: overlapDurationMs / (to - from) * 100, maxOriginalTaskDurationMs: Math.max(0, ...tasks.map(task => task.duration)), entries: tasks };
  }
  const clippedTotal = result.longTasks.entries.reduce((sum, task) => sum + Math.max(0, Math.min(task.startTime + task.duration, end) - Math.max(task.startTime, 0)), 0);
  assert.ok(Math.abs(Object.values(output).reduce((sum, phase) => sum + phase.overlapDurationMs, 0) - clippedTotal) < 0.001, 'Long-task phase overlaps must partition the observed interval');
  return output;
}
const timingFields = ['domContentLoaded', 'load', 'firstContentfulPaint', 'htmlAndCtaLayoutVisible', 'htmlAndCtaInViewport', 'firstGlDraw', 'sceneComplete'];
const report = {
  createdAt: new Date().toISOString(), scriptSha256: createHash('sha256').update(await readFile(new URL(import.meta.url))).digest('hex'),
  inputs: { baseline: 'baseline/metrics.json', candidate: 'candidate/metrics.json', baselineInventory: 'baseline/inventory.json', candidateInventory: 'candidate/inventory.json', candidateAfter: 'candidate/inventory-after.json', generation: 'generation.json' },
  method: {
    comparison: 'Unmodified-response primary visits only. Three cold runs per route/viewport; report all values and median/minimum/maximum. No run is discarded.',
    repeatedRegression: 'A median increase above 20% is repeated when at least two of three candidate observations exceed 1.2 times the baseline median. This is descriptive local evidence, not a statistical significance test. A zero baseline has no percentage ratio.',
    longTasks: 'Long tasks are partitioned by overlap duration into navigation-to-scene-ready startup, ready-to-active-window settling/early animation, and the final two-second active window. A boundary-crossing task can count in two overlap counts, but durations are split without duplication. Full original task duration and original entries are retained.',
    diagnostics: 'Separate patched renderer visits; their timings/transfers never enter primary medians. Visible candidate windows include active ambient animation; baseline visible windows may remain idle.',
    sourceProvenance: 'Candidate exact product-source/build inventories captured before measurement and again after generation audit. Frozen baseline serves a dist-only directory; source inventory comes from its immutable commit and current build files are compared with the preserved original baseline build inventory.',
    requestAudit: 'Inspect every primary Resource Timing pathname and identify detail/simulation named assets and chunks. Complete path lists and per-visit resources remain available; failed requests are separately included. Scene textures embedded in GLBs count within GLB body bytes.',
  },
  comparable: {
    script: baseline.scriptSha256 === candidate.scriptSha256,
    profile: isDeepStrictEqual(baseline.profile, candidate.profile),
    browser: isDeepStrictEqual(baseline.browser, candidate.browser),
    environment: isDeepStrictEqual(baseline.environment, candidate.environment),
    threeRunsEach: baseline.runsPerRouteAndViewport === 3 && candidate.runsPerRouteAndViewport === 3,
    sequential: baseline.finishedAt <= candidate.startedAt && candidate.finishedAt <= generation.startedAt,
  },
  measurementScriptSha256: candidate.scriptSha256, profile: candidate.profile, browser: candidate.browser,
  observedWebglBackends: [...new Set(candidate.results.flatMap(value => value.webgl.map(backend => backend.unmaskedRenderer ?? backend.renderer)))],
  detailedPerformanceReview: 'candidate/performance-review.json',
  sourceProvenance: { path: 'source-provenance.json', correctedPreRunHead: sourceProvenance.correctedPreRun.sourceHead, correctedPostRunHead: sourceProvenance.correctedPostRun.sourceHead, reconciledRepositoryHead: sourceProvenance.currentRepositoryHead, concurrentCommits: sourceProvenance.concurrentCommits, productContentsFrozen: sourceProvenance.productContentsFrozen, note: sourceProvenance.reconciliation, subsequentWorkingTreeNotice: sourceProvenance.subsequentWorkingTreeNotice },
  independentPerformanceDisposition: { path: 'performance-disposition.md', scope: 'Independent review of preserved pre-fix evidence accepted the approved richer-scene tradeoff with material software-render limitations. The fresh corrected-candidate metrics remain reported separately.', numerical20PercentThresholdPassed: false },
  times: { baseline: [baseline.startedAt, baseline.finishedAt], candidate: [candidate.startedAt, candidate.finishedAt], generation: [generation.startedAt, generation.finishedAt] },
  groups: [],
};
for (const route of ['/explore/', '/']) for (const width of [1440, 390]) {
  const matches = value => value.route === route && value.viewport.width === width;
  const a = baseline.results.filter(matches), b = candidate.results.filter(matches);
  assert.equal(a.length, 3); assert.equal(b.length, 3);
  const group = { route, viewport: b[0].viewport, timingsMs: {}, resources: {}, longTasks: {}, phaseLongTasks: {}, activeWindowGlDraws: compare(a.map(value => value.glDraws.duringActiveWindow), b.map(value => value.glDraws.duringActiveWindow)) };
  for (const field of timingFields) group.timingsMs[field] = compare(a.map(value => value.timingsMs[field]), b.map(value => value.timingsMs[field]));
  for (const category of ['javascript', 'model', 'texture', 'poster']) {
    group.resources[category] = {};
    for (const field of ['requestCount', 'transferSize', 'encodedBodySize', 'decodedBodySize']) group.resources[category][field] = compare(a.map(value => value.resources[category][field]), b.map(value => value.resources[category][field]));
  }
  for (const field of ['count', 'totalDuration', 'maxDuration']) group.longTasks[field] = compare(a.map(value => value.longTasks[field]), b.map(value => value.longTasks[field]));
  const pa = a.map(phases), pb = b.map(phases);
  for (const phase of ['startup', 'readyBeforeActiveWindow', 'activeWindow']) {
    group.phaseLongTasks[phase] = { baselineVisits: pa.map(value => value[phase]), candidateVisits: pb.map(value => value[phase]), comparisons: {} };
    for (const field of ['spanMs', 'taskOverlapCount', 'overlapDurationMs', 'longTaskOccupiedPercent', 'maxOriginalTaskDurationMs']) group.phaseLongTasks[phase].comparisons[field] = compare(pa.map(value => value[phase][field]), pb.map(value => value[phase][field]));
  }
  group.repeatedTimingRegressionsOver20Percent = Object.entries(group.timingsMs).filter(([, value]) => value.repeatedOver20Percent).map(([metric, value]) => ({ metric, medianPercentChange: value.medianPercentChange, qualifyingCandidateRuns: value.candidateRunsOverBaselineMedianBy20Percent }));
  group.modelTextureDecodedBytes = stats(b.map(value => value.modelTextureBudget.decodedBytes));
  const detailed = performanceDetails.groups.find(matches);
  group.loadingBreakdown = detailed.timings;
  group.detailedPhaseLongTasks = Object.fromEntries(Object.entries(detailed.phases).map(([phase, value]) => [phase, { durations: value.durations, occupiedPercent: value.occupiedPercent, overlapCounts: value.overlapCounts }]));
  group.candidateAnimationObservedEveryVisit = b.every(value => value.candidateAnimationObserved);
  group.primaryStateChecks = { baselineReady: a.every(value => value.readyObserved), candidateReady: b.every(value => value.readyObserved), candidatePosterReady: b.every(value => value.poster?.complete && value.poster?.naturalWidth > 0), noOverflow: [...a, ...b].every(value => value.overflow.scrollWidth <= value.overflow.innerWidth) };
  group.diagnostics = Object.fromEntries([['baseline', baseline], ['candidate', candidate]].map(([label, result]) => [label, result.rendererDiagnostics.filter(matches).map(value => ({ initiallyReduced: value.initiallyReduced, passed: value.passed, budgets: value.budgets, windows: value.windows.map(window => ({ kind: window.kind, notApplicable: window.notApplicable ?? false, passed: window.passed, failures: window.failures ?? [], durationMs: window.durationMs, glDrawCount: window.glDrawCount, renders: window.frames?.length, renderRateFps: window.renderRateFps, maxCalls: window.frames?.length ? Math.max(...window.frames.map(frame => frame.calls)) : 0, maxTriangles: window.frames?.length ? Math.max(...window.frames.map(frame => frame.triangles)) : 0, diagnosticScrollSpacerUsed: window.diagnosticScrollSpacerUsed ?? false })) }))]));
  report.groups.push(group);
}
const normalizeBuildPath = file => file.replace(/^dist\//, '');
function fileDiff(before, after, normalize = file => file) {
  const a = new Map(before.map(value => [normalize(value.path), value])), b = new Map(after.map(value => [normalize(value.path), value]));
  return [...new Set([...a.keys(), ...b.keys()])].sort().filter(file => a.get(file)?.sha256 !== b.get(file)?.sha256).map(file => ({ path: file, baseline: a.get(file) ?? null, candidate: b.get(file) ?? null }));
}
const sourceMap = new Map(baselineInventory.source.map(value => [value.path, value]));
const unchanged = file => ({ path: file.path, baselineSha256: sourceMap.get(file.path)?.sha256 ?? null, candidateSha256: file.sha256, equal: sourceMap.get(file.path)?.sha256 === file.sha256 });
const dependencies = candidateInventory.source.filter(value => ['package.json', 'package-lock.json'].includes(value.path)).map(unchanged);
const detailAssets = candidateInventory.source.filter(value => /^public\/assets\/(?:scenes|posters)\/detail-/.test(value.path)).map(unchanged);
const detailSources = candidateInventory.source.filter(value => /^(?:src|scripts)\//.test(value.path) && /detail/i.test(value.path)).map(unchanged);
const canonicalInputs = candidateInventory.source.filter(value => value.path === 'public/CNAME' || value.path === 'scripts/assets/infrastructure-state.mjs').map(unchanged);
const overviewModels = candidateInventory.source.filter(value => /^public\/assets\/scenes\/(?:district-|hub\.glb)/.test(value.path));
const overviewPosters = candidateInventory.source.filter(value => /^public\/assets\/posters\/overview-(?:desktop|mobile)\.webp$/.test(value.path)).map(value => ({ ...value, limit: value.path.includes('-desktop.') ? 220_000 : 150_000 }));
const assetInventory = candidateInventory.source.filter(value => /^public\/assets\/(?:scenes|posters)\//.test(value.path)).map(value => ({ ...value, baselineBytes: sourceMap.get(value.path)?.bytes ?? null, unchangedFromBaseline: sourceMap.get(value.path)?.sha256 === value.sha256 }));
report.inventory = {
  baselineSourceManifestSha256: baselineInventory.sourceManifestSha256, baselineBuildManifestSha256: baselineInventory.builtManifestSha256,
  candidateSourceManifestSha256: candidateInventory.sourceManifestSha256, candidateBuildManifestSha256: candidateInventory.builtManifestSha256,
  candidateSourceUnchangedThroughout: candidateInventory.sourceManifestSha256 === candidateAfter.sourceManifestSha256,
  candidateBuildUnchangedThroughout: candidateInventory.builtManifestSha256 === candidateAfter.builtManifestSha256,
  baselineBuildDifferencesFromPreservedOriginal: fileDiff(originalInventory.built, baselineInventory.built, normalizeBuildPath),
  dependencies, detailAssets, detailSources, canonicalInputs, assetInventory,
  overviewModels: { files: overviewModels, totalBytes: overviewModels.reduce((sum, value) => sum + value.bytes, 0), limit: 700_000 },
  overviewPosters,
  sourceChangesFromBaseline: fileDiff(baselineInventory.source, candidateInventory.source),
};
report.requests = Object.fromEntries([['baseline', baseline], ['candidate', candidate]].map(([label, result]) => {
  const paths = [...new Set(result.results.flatMap(value => value.allResources.map(resource => new URL(resource.name).pathname)))].sort();
  return [label, { paths, forbiddenDetailOrSimulationPaths: paths.filter(file => /detail|simulation/i.test(file)), requestedTexturePaths: [...new Set(result.results.flatMap(value => value.resources.texture.resources.map(resource => new URL(resource.name).pathname)))].sort(), failedRequests: result.results.flatMap(value => value.failedRequests.map(request => ({ route: value.route, width: value.viewport.width, run: value.run, ...request }))) }];
}));
report.generation = { passed: generation.passed, sourceOverlay: generation.sourceOverlay, fullCandidateAssetEquality: generation.fullAssets.every(value => value.equalToCandidate), fullMetadataDifferences: generation.fullMetadataAgainstCandidate, detailAssetsUnchanged: generation.fullAssets.filter(value => value.path.includes('/detail-')).every(value => value.equalToBaseline), partialUnrequestedMetadataPreserved: generation.partialUnrequestedMetadata.every(value => value.equal), partialUnrequestedAssetsPreserved: generation.partialUnrequestedAssets.every(value => value.equal), partialUnrequestedAssetCount: generation.partialUnrequestedAssets.length, disposableWorktree: generation.disposableWorktree };
report.checks = {
  baselineMeasurementPassed: baseline.passed, candidateMeasurementPassed: candidate.passed, comparable: Object.values(report.comparable).every(Boolean),
  productFreezePreserved: report.inventory.candidateSourceUnchangedThroughout && report.inventory.candidateBuildUnchangedThroughout,
  baselineBuildPreserved: report.inventory.baselineBuildDifferencesFromPreservedOriginal.length === 0,
  dependenciesPreserved: dependencies.length === 2 && dependencies.every(value => value.equal),
  detailsPreserved: detailAssets.length === 8 && detailAssets.every(value => value.equal) && detailSources.every(value => value.equal) && report.generation.detailAssetsUnchanged,
  overviewModelBudget: report.inventory.overviewModels.totalBytes <= 700_000,
  overviewPosterBudgets: overviewPosters.length === 2 && overviewPosters.every(value => value.bytes <= value.limit),
  noDetailOrSimulationRequests: report.requests.candidate.forbiddenDetailOrSimulationPaths.length === 0,
  noFailedPrimaryRequests: report.requests.candidate.failedRequests.length === 0 && report.requests.baseline.failedRequests.length === 0,
  generationPassed: generation.passed,
};
report.correctnessAndBudgetChecksPassed = Object.values(report.checks).every(Boolean);
report.performanceRegressionsObserved = report.groups.some(group => group.repeatedTimingRegressionsOver20Percent.length > 0);
report.repeatedLongTaskTotalRegressions = report.groups.map(group => ({ route: group.route, viewport: group.viewport, repeatedOver20Percent: group.longTasks.totalDuration.repeatedOver20Percent, medianPercentChange: group.longTasks.totalDuration.medianPercentChange }));
await writeFile(new URL('comparison.json', root), JSON.stringify(report, null, 2) + '\n');
const n = value => typeof value === 'number' ? value.toFixed(1) : 'n/a';
const change = value => value === null ? 'n/a' : `${value >= 0 ? '+' : ''}${n(value)}%`;
const label = group => `${group.route === '/' ? 'Home' : 'Atlas'} ${group.viewport.width}×${group.viewport.height}`;
const timingRows = report.groups.map(group => `| ${label(group)} | ${n(group.timingsMs.sceneComplete.baseline.median)} | ${n(group.timingsMs.sceneComplete.candidate.median)} | ${change(group.timingsMs.sceneComplete.medianPercentChange)} | ${group.timingsMs.sceneComplete.candidateRunsOverBaselineMedianBy20Percent}/3 | ${n(group.timingsMs.firstContentfulPaint.baseline.median)} → ${n(group.timingsMs.firstContentfulPaint.candidate.median)} |`).join('\n');
const longRows = report.groups.flatMap(group => Object.entries(group.detailedPhaseLongTasks).map(([phase, data]) => `| ${label(group)} | ${phase} | ${n(data.durations.baselineMedian)} | ${n(data.durations.candidateMedian)} | ${n(data.overlapCounts.candidateMedian)} | ${n(data.occupiedPercent.candidateMedian)}% |`)).join('\n');
const loadingRows = report.groups.map(group => `| ${label(group)} | ${n(group.loadingBreakdown.lastModelResponseEnd.baselineMedian)} → ${n(group.loadingBreakdown.lastModelResponseEnd.candidateMedian)} | ${n(group.loadingBreakdown.lastModelToFirstDraw.baselineMedian)} → ${n(group.loadingBreakdown.lastModelToFirstDraw.candidateMedian)} | ${n(group.loadingBreakdown.firstDrawToReady.baselineMedian)} → ${n(group.loadingBreakdown.firstDrawToReady.candidateMedian)} | ${n(group.loadingBreakdown.lastModelToReady.baselineMedian)} → ${n(group.loadingBreakdown.lastModelToReady.candidateMedian)} |`).join('\n');
const totalLongTaskRows = report.groups.map(group => `| ${label(group)} | ${n(group.longTasks.totalDuration.baseline.median)} | ${n(group.longTasks.totalDuration.candidate.median)} | ${change(group.longTasks.totalDuration.medianPercentChange)} | ${group.longTasks.totalDuration.candidateRunsOverBaselineMedianBy20Percent}/3 |`).join('\n');
const resourceRows = report.groups.map(group => `| ${label(group)} | ${group.resources.javascript.encodedBodySize.baseline.median} → ${group.resources.javascript.encodedBodySize.candidate.median} | ${group.resources.model.decodedBodySize.baseline.median} → ${group.resources.model.decodedBodySize.candidate.median} | ${group.resources.poster.encodedBodySize.baseline.median} → ${group.resources.poster.encodedBodySize.candidate.median} | ${group.resources.texture.decodedBodySize.candidate.median} |`).join('\n');
const diagnosticRows = report.groups.map(group => {
  const normal = group.diagnostics.candidate.find(value => !value.initiallyReduced), reduced = group.diagnostics.candidate.find(value => value.initiallyReduced);
  const active = normal.windows.filter(window => ['active-initial', 'resumed', 'preference-restored', 'visibility-restored', 'viewport-restored'].includes(window.kind));
  const zero = ['paused', 'reduced-dynamic', 'hidden', 'offscreen'].map(kind => normal.windows.find(window => window.kind === kind)?.glDrawCount);
  return `| ${label(group)} | ${normal.budgets.maxCalls} | ${normal.budgets.maxTriangles} | ${n(Math.min(...active.map(window => window.renderRateFps)))}–${n(Math.max(...active.map(window => window.renderRateFps)))} | ${zero.join(' / ')} | ${reduced.windows[0].glDrawCount} |`;
}).join('\n');
const regressions = report.groups.flatMap(group => group.repeatedTimingRegressionsOver20Percent.map(value => `- ${label(group)}, ${value.metric}: ${change(value.medianPercentChange)}, ${value.qualifyingCandidateRuns}/3 candidate runs above 1.2× baseline median.`)).join('\n') || '- None.';
const failed = Object.entries(report.checks).filter(([, passed]) => !passed).map(([name]) => name);
const markdown = `# Lighting and motion measurement comparison\n\nExecuted against frozen baseline \`${baseline.sourceCommit}\` and uncommitted candidate \`${candidate.sourceCommit}\`. Correctness/budget evidence ${report.correctnessAndBudgetChecksPassed ? 'passed' : 'has failures: ' + failed.join(', ')}. Repeated timing regressions ${report.performanceRegressionsObserved ? 'were observed and are listed below' : 'were not observed'}. Visible animation changes the candidate workload; its active observation is not idle.\n\n## Method and provenance\n\nBoth builds used unchanged measurement script SHA-256 \`${report.measurementScriptSha256}\`, the same primary profile, and ${candidate.browser.name} ${candidate.browser.version}. Baseline ran ${baseline.startedAt}–${baseline.finishedAt}; candidate ran ${candidate.startedAt}–${candidate.finishedAt}; the separate generation audit ran ${generation.startedAt}–${generation.finishedAt}. Each route/viewport has three fresh cold visits with decimal 10Mbps/1Mbps, 40ms latency, CPU ×4 and DPR 1. The mobile visual is scrolled into view after DCL. Primary responses were not patched; exact renderer diagnostics ran separately.\n\nCandidate source manifest: \`${report.inventory.candidateSourceManifestSha256}\`. Candidate build manifest: \`${report.inventory.candidateBuildManifestSha256}\`. Both remained unchanged through the final inventory. The baseline serving directory contains dist only; source hashes come from immutable commit objects, while every current build file is compared with the preserved original baseline inventory (${report.inventory.baselineBuildDifferencesFromPreservedOriginal.length} differences). Exact manifests and all raw observations are linked below.\n\n## Primary medians\n\nTimes are milliseconds. The scene-complete boundary is the ready-state observation after overview loading and a successful draw. FCP is browser-reported first contentful paint. Layout heading/CTA observations, all three samples, min/max and other timing fields are in comparison.json.\n\n| Condition | Baseline scene complete | Candidate scene complete | Change | Candidate runs >20% | FCP baseline → candidate |\n| --- | ---: | ---: | ---: | ---: | ---: |\n${timingRows}\n\nA repeated regression means a median increase above 20% and at least two of three candidate runs above 1.2× the baseline median. This is descriptive local evidence, not a significance test. No run was discarded.\n\n${regressions}\n\n## Phase-separated long tasks\n\nDurations below are median milliseconds of long-task overlap in each phase. Startup ends at scene ready; readyBeforeActiveWindow includes settling and any already-running movement; activeWindow is the final two-second visible interval. Boundary-crossing duration is partitioned without duplication; overlap counts may include one task in two phases. Primary raw task start times and durations are preserved. Ongoing animation cost must be assessed separately from startup.\n\n| Condition | Phase | Baseline long-task ms | Candidate long-task ms | Candidate task overlaps | Candidate phase occupied |\n| --- | --- | ---: | ---: | ---: | ---: |\n${longRows}\n\n## Requested resource bodies\n\nBytes below are primary medians. JavaScript and posters use encoded body bytes; models/textures use decoded body bytes so transport compression does not hide the authored payload. Complete transfer/header totals and every resource URL are retained.\n\n| Condition | JavaScript baseline → candidate | Models baseline → candidate | Poster baseline → candidate | Candidate external textures |\n| --- | ---: | ---: | ---: | ---: |\n${resourceRows}\n\nAll four candidate overview model files total ${report.inventory.overviewModels.totalBytes} bytes, within 700,000. Candidate primary detail/simulation-named request paths: ${report.requests.candidate.forbiddenDetailOrSimulationPaths.length}; failed primary requests: ${report.requests.candidate.failedRequests.length}. Review the full pathname inventory in comparison.json. The two package manifests and eight detail GLB/poster files ${report.checks.dependenciesPreserved && report.checks.detailsPreserved ? 'match the original baseline' : 'require review'}; dedicated detail source hashes are also recorded.\n\n## Separate renderer and lifecycle diagnostics\n\nCalls and triangles are actual \`renderer.info.render\` snapshots, with one injection/renderer and autoReset enabled. Active rates are observed render counts divided by actual two-second window durations, not a promise of 24fps delivery. The cap is at most 24fps, with one boundary-frame allowance. These diagnostic responses were patched and their timings/transfers do not enter primary medians.\n\n| Condition | Maximum calls/render | Maximum triangles/render | Active fps range | Paused / dynamic reduced / hidden / offscreen GL draws | Initial reduced GL draws |\n| --- | ---: | ---: | ---: | --- | ---: |\n${diagnosticRows}\n\nThe baseline renderer was measured separately and its absent Pause control is not applicable. All candidate stopped-state windows settle for at least 500ms before observing two seconds. Hidden state is an emulated document visibility getter/event signal that keeps JavaScript runnable; it does not establish physical background-tab behavior. Offscreen checks use real scrolling and IntersectionObserver; the raw window records disclose any inert spacer used to obtain enough document scroll range. Initially reduced motion has separate fresh visits.\n\n## Generation and preservation\n\nFull and hub-only partial generation ${generation.passed ? 'passed' : 'require review'} in disposable checkout \`${generation.disposableWorktree}\`. The full run checks six GLBs, sixteen posters, eight metadata entries and three district placements, exact reproduction of candidate bytes/metadata, and baseline detail preservation. The partial run checks unrequested metadata and all ${report.generation.partialUnrequestedAssetCount} unrequested asset byte hashes against saved full-generation snapshots. Nothing was copied back to the candidate. The checkout is retained for review.\n\n## Limits and raw evidence\n\nThis local headless Chromium/WebGL backend with CPU throttling is not a physical mobile GPU measurement. Three runs do not establish field distributions or statistical significance. Common observation wrappers add overhead. Playwright's reported default full-Chrome executable path can be absent while the installed headless-shell actually runs; the running browser version above is the observed version. Motion recordings, visual composition review and the repository regression suite are separate coordinator-owned evidence.\n\n- [Baseline raw metrics](baseline/metrics.json), [candidate raw metrics](candidate/metrics.json), [machine-readable comparison](comparison.json).\n- [Baseline inventory](baseline/inventory.json), [candidate frozen inventory](candidate/inventory.json), [candidate final inventory](candidate/inventory-after.json).\n- [Generation audit](generation.json), [measurement method](README.md).\n`;
let finalMarkdown = markdown.replace('## Method and provenance', 'The [independent performance disposition](performance-disposition.md) accepted the richer-scene tradeoff after an explicit review of the earlier preserved run, with material software-rendering limits. The >20% threshold was triggered; it is not a numerical pass. Corrected-candidate results below remain independently visible. The [first failed candidate](candidate-before-mql-fix/performance-review.md) is preserved separately.\n\n## Method and provenance');
finalMarkdown = finalMarkdown.replace('Both remained unchanged through the final inventory.', `Both remained unchanged through the final inventory. The corrected pre-run inventory records HEAD ${String.fromCharCode(96)}${sourceProvenance.correctedPreRun.sourceHead}${String.fromCharCode(96)}; the post-run inventory records ${String.fromCharCode(96)}${sourceProvenance.correctedPostRun.sourceHead}${String.fromCharCode(96)}. The reconciled repository HEAD is ${String.fromCharCode(96)}${sourceProvenance.currentRepositoryHead}${String.fromCharCode(96)}. Concurrent System View content was already present in the corrected pre-run files, then committed by separate work as 16c7e96 (feature) and 72e1b93 (documentation). These commits are preserved and are not attributed to Task C. Git metadata advanced without changing the measured product-file contents. [Source provenance](source-provenance.json) records all seven source-path differences from the first candidate and direct HTML/requested-bundle hash/byte comparisons; those artifact differences do not establish timing causality.`);
finalMarkdown = finalMarkdown.replace('## Phase-separated long tasks', `## Observable loading boundaries\n\nEach cell below shows baseline → corrected candidate in milliseconds. Model response completion and first-GL/ready markers do not separately isolate parsing, scene assembly, shader compilation or GPU completion. Earlier model work may overlap later downloads, and medians do not add arithmetically. See the [detailed performance review](candidate/performance-review.md) for all samples and interpretation.\n\n| Condition | Last model response | Last model → first GL | First GL → ready | Last model → ready |\n| --- | ---: | ---: | ---: | ---: |\n${loadingRows}\n\n## Phase-separated long tasks`);
finalMarkdown = finalMarkdown.replace('## Requested resource bodies', `Total observed long-task duration also crosses the repeated 20% threshold. These totals include authorized ongoing animation and must not be described as startup-only work or idle work.\n\n| Condition | Baseline total long-task ms | Candidate total long-task ms | Change | Candidate runs >20% |\n| --- | ---: | ---: | ---: | ---: |\n${totalLongTaskRows}\n\n## Requested resource bodies`);
finalMarkdown = finalMarkdown.replace('## Limits and raw evidence', `Observed WebGL backend: ${report.observedWebglBackends.map(value => String.fromCharCode(96) + value + String.fromCharCode(96)).join(', ')}. The sustained active long-task occupancy and low observed frame delivery are material limits of this measured software backend. A 24fps maximum does not establish smoothness or low cost.\n\n## Limits and raw evidence`);
finalMarkdown = finalMarkdown.replace('## Limits and raw evidence\n\n', `## Limits and raw evidence\n\n${sourceProvenance.subsequentWorkingTreeNotice}\n\n`);
await writeFile(new URL('comparison.md', root), finalMarkdown);
console.log(JSON.stringify({ correctnessAndBudgetChecksPassed: report.correctnessAndBudgetChecksPassed, checks: report.checks, performanceRegressionsObserved: report.performanceRegressionsObserved, repeatedTimingRegressions: report.groups.map(group => ({ condition: label(group), regressions: group.repeatedTimingRegressionsOver20Percent })), sourceManifestSha256: report.inventory.candidateSourceManifestSha256, buildManifestSha256: report.inventory.candidateBuildManifestSha256 }, null, 2));
if (!report.correctnessAndBudgetChecksPassed) process.exitCode = 1;
