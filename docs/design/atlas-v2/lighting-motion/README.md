# Lighting and motion evidence

Execution status: the corrected frozen candidate `lighting-motion-native-preference` passed all 12 primary and eight diagnostic visits; the separate full/partial generation audit passed. Exact source/build manifests remained unchanged through the final inventory. See [comparison.md](comparison.md), [machine-readable comparison](comparison.json) and [corrected performance review](candidate/performance-review.md). These functional and budget results do not erase repeated timing regressions: corrected scene-ready medians are 38.8–52.7% later than original main, with all three runs per condition above the 20% review threshold. Ongoing software rendering remains expensive. The [independent performance disposition](performance-disposition.md) records explicit review of the richer-scene tradeoff; its final section uses the corrected measurements above.

The first frozen candidate failed dynamic reduced-motion control state and authored-pose restoration. Its raw data and matching manifests remain in [candidate-before-mql-fix/](candidate-before-mql-fix/), with [its separate performance review](candidate-before-mql-fix/performance-review.md). No failed or slower sample was discarded or blended with corrected results.

Preparation was syntax checked at 2026-09-12T17:49:54Z. Other build, capture and regression artifacts in this directory belong to the coordinator and retain their own status.

## Executed measurements and generation

| Collection | UTC interval | Result |
| --- | --- | --- |
| Fresh baseline | 18:29:38.077–18:32:28.166, 2026-09-12 | 12 primary + eight diagnostics passed |
| First frozen candidate | 18:33:06.265–18:36:26.518, 2026-09-12 | 12 primary passed; four dynamic reduced-motion control failures; initially reduced motion and other lifecycle windows passed |
| Corrected frozen candidate | 18:59:04.246–19:02:28.956, 2026-09-12 | 12 primary + eight diagnostics passed |
| Disposable full/partial generation | 19:02:59.504–19:03:11.861, 2026-09-12 | Exact full reproduction and partial preservation passed |

The unchanged measurement script was used for all collections. Baseline exact snapshots were 727 calls and 23,582 triangles per render; both candidate runs stayed at 131 calls and 18,072 triangles. Corrected candidate paused, dynamic/initial reduced, hidden and offscreen windows had zero GL draws and the expected control states; resumed/restored windows rendered again. The earlier native production MQL probe reproduced the pre-fix failure even unpatched and unthrottled; the minimal standalone timer fixture did not reproduce it. See [minimal probe](mql-diagnostic.json) and [production probe](production-mql-diagnostic.json). These diagnosis files describe the preserved pre-fix source, not a new failure of the corrected build.

Candidate model assets total 485,724 bytes; requested overview posters are 70,534 desktop and 58,790 mobile bytes. Both candidate freezes stayed unchanged through their matching post-run inventories. Corrected source/build manifests are `9586cb654dbb715e353f2c44aa76b16546887eb60f1e792940606a9950a6fea7` / `907b9ba9ffce0932baf40a97f0e00c4f00171d10f0bf3d336dd9461a716f3519`. All 73 current baseline build files match the preserved original baseline inventory. The baseline serving directory now retains `dist` only, so source hashes were read from immutable commit objects; the unsuccessful archive-source probe is retained as `baseline/inventory.archive-probe.json`. Both package manifests, eight detail GLB/poster assets, `ProjectDetail.astro`, `infrastructure-state.mjs` and `CNAME` match original main. Primary request lists contain no detail/simulation paths, no external texture requests and no failed requests.

The corrected pre-run inventory still records HEAD `773022dee346f9e614b4b227aaf1b38fa721ec1c`, but already contains concurrent System View changes authored by separate work. They were committed during collection as `16c7e96267799d1aa1bb18d2b38e160abdfc1840`, which the post-run inventory records. The later documentation commit advances reconciled HEAD to `72e1b9341619364c12d292960385b3fa452b0e9d`. Product-source and build contents stayed frozen despite these Git metadata changes. Preserve and do not attribute those concurrent commits to Task C. [source-provenance.json](source-provenance.json) lists the source delta and direct Atlas/Home HTML and requested-bundle hashes/bytes without inferring timing causality. The corrected candidate is not described as an overall one-file source delta.

Additional concurrent work changed three System View components and added SystemGraphConnectors after measurement, subsequently committed as `1848ef1`. The [integration inventory](integration/inventory-before.json) and [comparison with the measured files](integration/changes-from-measured.json) show that only the three project HTML pages and their CSS changed in the build. Atlas/Home HTML, every JavaScript bundle, models and posters remain byte-identical to the measured version. Complete browser coexistence checks are recorded separately in checks.json; no project-page performance measurement is implied. The original measured manifests remain intact.

The binding scope is [lighting-motion-map-plan.md](../lighting-motion-map-plan.md). The user authorized visible ambient movement, superseding the older visible-idle requirement. The moving candidate must render while visible and running, provide Pause/Resume on Atlas and Home, and stop drawing after settling when paused, reduced-motion, hidden or offscreen. Initial posters and the first complete frame retain the authored t=0 pose. Movement is capped at 24fps; candidate render budgets are 150 calls and 100,000 triangles, with models and textures at most 700,000 bytes. Request inventories must confirm the absence of detail and simulation assets.

## Comparable primary measurements

Run the fresh static baseline and frozen candidate sequentially with this directory's same `measure.mjs` file. The final `baseline` or `candidate` argument changes assertions only; it does not change the primary timing profile. Keep the script identical between invocations and verify its recorded SHA-256 in both outputs.

The shared profile is:

- Atlas `/explore/` and Home `/`, at 1440×900 and 390×844, with three cold visits per condition.
- Fresh contexts, cleared and disabled cache, decimal 10Mbps download and 1Mbps upload, 40ms network latency, CPU ×4, DPR 1, headless Chromium and `no-preference` motion.
- Immediately after DOMContentLoaded, scroll the mobile visual into view to trigger the deferred Home preview. Desktop starts at scroll 0. Record the DCL heading/CTA snapshot before scrolling.
- Begin the two-second visible active observation after `max(load + 3000ms, ready + 500ms)`. Report `activeWindowStart`, `activeWindowEnd`, `activeWindowDuration` and `duringActiveWindow`, along with actual visibility, geometry, media preference and motion-control state at both ends.

The static baseline may have no draws in its primary window. The candidate must show real GL draws with its control running. The moving candidate's window is not an idle window and has no zero-draw expectation. Accumulated GL draws over two seconds are different from calls in one renderer frame.

Primary responses remain unmodified. Retain heading/CTA observations, poster readiness, scene-complete timing, long tasks, all resource entries, and JavaScript/model/texture/poster transfer totals. The decoded model and recognized texture bodies are checked against the candidate byte limit; review the full request and asset inventory for classification gaps and forbidden detail/simulation requests. Three cold visits describe this local build, not a physical mobile GPU or broad field-performance sample.

## Separate diagnostic visits

After all twelve primary visits, run four normal lifecycle diagnostics and four separate initially reduced-motion diagnostics. Only these visits intercept JavaScript responses to wrap the exact Three.js renderer. The script asserts one injection, one renderer, available per-render snapshots and `renderer.info.autoReset === true`. Exclude diagnostic timings and transfers from primary medians because response routing changes them.

Normal diagnostics observe initial activity, Pause, Resume, dynamic reduced motion, restored preference, a hidden visibility signal, restored visibility, real offscreen scrolling and return to the viewport. Each window lasts two seconds after at least 500ms settling. Paused, reduced-motion, hidden and offscreen windows require zero GL draws. Visible resumed candidate windows require actual renders. Initially reduced motion has its own fresh visit and must remain at zero draws after settling.

The static baseline's absent Pause/Resume control is explicitly `notApplicable`; an absent candidate control fails. Candidate render snapshots must remain within 150 calls and 100,000 triangles. The settled active rate is actual render count divided by window duration, with one boundary frame allowed at the 24fps threshold.

Two diagnostic method limits are explicit in the JSON:

- Hidden-state diagnostics override `document.visibilityState` and `document.hidden`, dispatch `visibilitychange`, then restore the descriptors. This matches the repository lifecycle tests and keeps JavaScript runnable to test cancellation. It is an emulated application lifecycle signal, not a real OS/background-tab integration measurement.
- Offscreen diagnostics use real document scroll, geometry and IntersectionObserver. If natural scroll range is insufficient, append one inert viewport-height spacer at document end. Record spacer use and remove it before returning the visual to view. This checks observer suspension but temporarily changes document height.

## Disposable generation audit

`check-generation.mjs` creates a detached disposable checkout from `773022dee346f9e614b4b227aaf1b38fa721ec1c`, overlays frozen candidate generation sources and snapshots candidate assets/metadata. Its source overlay includes the shared `atlas-world.mjs` and its new `atlas-terrain.mjs` import. Runtime playback helpers are not generator dependencies.

The audit runs full generation and hub-only partial generation. It checks six GLBs, sixteen posters, eight metadata entries and three district placements; exact candidate asset/metadata reproduction; detail GLB/poster/metadata preservation against the original baseline; preservation of unrequested metadata after injecting stale entries only in the disposable checkout; and all 19 unrequested asset byte hashes against saved full-generation snapshots after the hub-only partial run. The last byte-preservation check was added after review, before any audit execution. If WebP bytes differ, pixel differences are recorded. Generated files are never copied back to the candidate. Retain the checkout for review before any cleanup.

## Execution commands and artifacts

The measurement and generation sequence is complete. Final browser regression checks are separate from this measurement sequence. The quiet sequence was baseline, first candidate, separately authorized diagnosis, corrected candidate after the renewed freeze, and finally the disposable generation audit. The first failed candidate directory remains intact. Future collection must retain its own source/build freeze and keep generation, builds, other browser suites, captures and other benchmarks stopped during measurement.

```sh
rtk node docs/design/atlas-v2/lighting-motion/measure.mjs "$ATLAS_BASELINE_URL" docs/design/atlas-v2/lighting-motion/baseline/metrics.json "$ATLAS_BASELINE_SOURCE" baseline
rtk node docs/design/atlas-v2/lighting-motion/measure.mjs "$ATLAS_CANDIDATE_URL" docs/design/atlas-v2/lighting-motion/candidate/metrics.json "$ATLAS_CANDIDATE_SOURCE" candidate
rtk node docs/design/atlas-v2/lighting-motion/check-generation.mjs
```

Executed outputs are `baseline/metrics.json`, `candidate/metrics.json`, `generation.json`, both source/build inventories, `comparison.md`/`.json`, and per-candidate `performance-review.md`/`.json`. The audit checkout `/tmp/atlas-v2-lighting-motion-generation-IX1TX6` remains available for review; it was not copied back or cleaned up. First-frame alignment and visible movement captures belong to the coordinated visual verification, not to timing claims from this script. Existing evidence for earlier approved/rejected iterations remains preserved outside this directory.

Syntax-only verification completed successfully with:

```sh
rtk node --check docs/design/atlas-v2/lighting-motion/measure.mjs
rtk node --check docs/design/atlas-v2/lighting-motion/check-generation.mjs
```

Current script SHA-256 values (measurement unchanged; generation extended after review):

| Script | SHA-256 |
| --- | --- |
| `measure.mjs` | `d0984271f5080cefd9eec2341ab5a3479e03c3d8554c5c949ba97b9f0babcf87` |
| `check-generation.mjs` | `19b7c8b6bc9c2cf35ddc94ec8826268058ddce7fafa3187a5f92d5459cc82363` |

The executable path reported by Playwright can name an absent full-Chrome default while headless-shell is the installed browser. Record the actual running browser version and preserve that caveat in the executed report.

The final verification subsequently moved to a detached snapshot because the separate task continued changing tests, the smoke invocation and project labels. The snapshot reproduces the complete browser-tested source/build manifests exactly; 112 browser cases,49unit passes,13built pages and16smoke asset checks are recorded in [checks.json](checks.json). The original in-progress unit failure and the mixed-snapshot smoke attempt remain archived. This does not assert that later unrelated working-tree changes pass. The frozen preview is http://localhost:4328/explore/; [snapshot scope](integration/verification-snapshot.json).
