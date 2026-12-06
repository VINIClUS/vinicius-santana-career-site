# Lighting and motion measurement comparison

Executed against frozen baseline `773022dee346f9e614b4b227aaf1b38fa721ec1c` and uncommitted candidate `lighting-motion-native-preference`. Correctness/budget evidence passed. Repeated timing regressions were observed and are listed below. Visible animation changes the candidate workload; its active observation is not idle.

The [independent performance disposition](performance-disposition.md) accepted the richer-scene tradeoff after explicit reviews of both the preserved first run and the final corrected measurements, with material software-rendering limits. The >20% threshold was triggered; it is not a numerical pass. Corrected-candidate results below remain independently visible. The [first failed candidate](candidate-before-mql-fix/performance-review.md) is preserved separately.

## Method and provenance

Both builds used unchanged measurement script SHA-256 `d0984271f5080cefd9eec2341ab5a3479e03c3d8554c5c949ba97b9f0babcf87`, the same primary profile, and Chromium 153.0.8010.12. Baseline ran 2026-09-12T18:29:38.077Z–2026-09-12T18:32:28.166Z; candidate ran 2026-09-12T18:59:04.246Z–2026-09-12T19:02:28.956Z; the separate generation audit ran 2026-09-12T19:02:59.504Z–2026-09-12T19:03:11.861Z. Each route/viewport has three fresh cold visits with decimal 10Mbps/1Mbps, 40ms latency, CPU ×4 and DPR 1. The mobile visual is scrolled into view after DCL. Primary responses were not patched; exact renderer diagnostics ran separately.

Candidate source manifest: `9586cb654dbb715e353f2c44aa76b16546887eb60f1e792940606a9950a6fea7`. Candidate build manifest: `907b9ba9ffce0932baf40a97f0e00c4f00171d10f0bf3d336dd9461a716f3519`. Both remained unchanged through the final inventory. The corrected pre-run inventory records HEAD `773022dee346f9e614b4b227aaf1b38fa721ec1c`; the post-run inventory records `16c7e96267799d1aa1bb18d2b38e160abdfc1840`. At the first reconciliation, repository HEAD was `72e1b9341619364c12d292960385b3fa452b0e9d`. Concurrent System View content was already present in the corrected pre-run files, then committed by separate work as 16c7e96 (feature) and 72e1b93 (documentation). These commits are preserved and are not attributed to Task C. Git metadata advanced without changing the measured product-file contents. [Source provenance](source-provenance.json) records all seven source-path differences from the first candidate and direct HTML/requested-bundle hash/byte comparisons; those artifact differences do not establish timing causality. The baseline serving directory contains dist only; source hashes come from immutable commit objects, while every current build file is compared with the preserved original baseline inventory (0 differences). Exact manifests and all raw observations are linked below.

## Primary medians

Times are milliseconds. The scene-complete boundary is the ready-state observation after overview loading and a successful draw. FCP is browser-reported first contentful paint. Layout heading/CTA observations, all three samples, min/max and other timing fields are in comparison.json.

| Condition | Baseline scene complete | Candidate scene complete | Change | Candidate runs >20% | FCP baseline → candidate |
| --- | ---: | ---: | ---: | ---: | ---: |
| Atlas 1440×900 | 1128.0 | 1566.2 | +38.8% | 3/3 | 276.0 → 288.0 |
| Atlas 390×844 | 1103.9 | 1563.7 | +41.7% | 3/3 | 240.0 → 252.0 |
| Home 1440×900 | 1074.5 | 1545.0 | +43.8% | 3/3 | 340.0 → 408.0 |
| Home 390×844 | 1058.7 | 1616.8 | +52.7% | 3/3 | 288.0 → 344.0 |

A repeated regression means a median increase above 20% and at least two of three candidate runs above 1.2× the baseline median. This is descriptive local evidence, not a significance test. No run was discarded.

- Atlas 1440×900, firstGlDraw: +38.7%, 3/3 candidate runs above 1.2× baseline median.
- Atlas 1440×900, sceneComplete: +38.8%, 3/3 candidate runs above 1.2× baseline median.
- Atlas 390×844, firstGlDraw: +40.4%, 3/3 candidate runs above 1.2× baseline median.
- Atlas 390×844, sceneComplete: +41.7%, 3/3 candidate runs above 1.2× baseline median.
- Home 1440×900, domContentLoaded: +24.3%, 2/3 candidate runs above 1.2× baseline median.
- Home 1440×900, load: +24.2%, 2/3 candidate runs above 1.2× baseline median.
- Home 1440×900, firstGlDraw: +44.4%, 3/3 candidate runs above 1.2× baseline median.
- Home 1440×900, sceneComplete: +43.8%, 3/3 candidate runs above 1.2× baseline median.
- Home 390×844, firstGlDraw: +52.4%, 3/3 candidate runs above 1.2× baseline median.
- Home 390×844, sceneComplete: +52.7%, 3/3 candidate runs above 1.2× baseline median.

## Observable loading boundaries

Each cell below shows baseline → corrected candidate in milliseconds. Model response completion and first-GL/ready markers do not separately isolate parsing, scene assembly, shader compilation or GPU completion. Earlier model work may overlap later downloads, and medians do not add arithmetically. See the [detailed performance review](candidate/performance-review.md) for all samples and interpretation.

| Condition | Last model response | Last model → first GL | First GL → ready | Last model → ready |
| --- | ---: | ---: | ---: | ---: |
| Atlas 1440×900 | 823.1 → 1076.9 | 234.1 → 379.8 | 86.4 → 112.7 | 314.5 → 492.5 |
| Atlas 390×844 | 784.2 → 1056.8 | 230.4 → 386.8 | 86.3 → 120.1 | 317.7 → 506.9 |
| Home 1440×900 | 803.6 → 1095.6 | 186.8 → 325.9 | 90.2 → 123.5 | 268.8 → 449.4 |
| Home 390×844 | 784.9 → 1132.1 | 194.0 → 376.0 | 85.8 → 132.4 | 273.8 → 511.1 |

## Phase-separated long tasks

Durations below are median milliseconds of long-task overlap in each phase. Startup ends at scene ready; readyBeforeActiveWindow includes settling and any already-running movement; activeWindow is the final two-second visible interval. Boundary-crossing duration is partitioned without duplication; overlap counts may include one task in two phases. Primary raw task start times and durations are preserved. Ongoing animation cost must be assessed separately from startup.

| Condition | Phase | Baseline long-task ms | Candidate long-task ms | Candidate task overlaps | Candidate phase occupied |
| --- | --- | ---: | ---: | ---: | ---: |
| Atlas 1440×900 | navigationThroughModelResponses | 183.0 | 198.0 | 2.0 | 18.3% |
| Atlas 1440×900 | postModelBeforeFirstDraw | 149.3 | 329.3 | 2.0 | 85.8% |
| Atlas 1440×900 | firstDrawThroughReady | 86.4 | 112.7 | 1.0 | 100.0% |
| Atlas 1440×900 | readyBeforeActiveWindow | 249.3 | 1889.9 | 7.0 | 96.6% |
| Atlas 1440×900 | activeWindow | 0.0 | 1904.0 | 9.0 | 86.8% |
| Atlas 390×844 | navigationThroughModelResponses | 162.0 | 187.0 | 2.0 | 18.1% |
| Atlas 390×844 | postModelBeforeFirstDraw | 151.5 | 337.0 | 2.0 | 85.8% |
| Atlas 390×844 | firstDrawThroughReady | 86.3 | 120.1 | 1.0 | 100.0% |
| Atlas 390×844 | readyBeforeActiveWindow | 138.3 | 1653.9 | 15.0 | 92.6% |
| Atlas 390×844 | activeWindow | 0.0 | 1829.0 | 22.0 | 87.9% |
| Home 1440×900 | navigationThroughModelResponses | 164.0 | 219.0 | 1.0 | 20.0% |
| Home 1440×900 | postModelBeforeFirstDraw | 72.6 | 304.0 | 2.0 | 93.3% |
| Home 1440×900 | firstDrawThroughReady | 90.2 | 123.5 | 1.0 | 100.0% |
| Home 1440×900 | readyBeforeActiveWindow | 223.7 | 1838.5 | 15.0 | 94.8% |
| Home 1440×900 | activeWindow | 0.0 | 1856.0 | 15.0 | 90.1% |
| Home 390×844 | navigationThroughModelResponses | 155.0 | 197.0 | 1.0 | 18.0% |
| Home 390×844 | postModelBeforeFirstDraw | 136.1 | 350.9 | 2.0 | 93.3% |
| Home 390×844 | firstDrawThroughReady | 85.8 | 132.4 | 1.0 | 100.0% |
| Home 390×844 | readyBeforeActiveWindow | 209.9 | 1759.0 | 15.0 | 95.5% |
| Home 390×844 | activeWindow | 0.0 | 1789.0 | 15.0 | 88.4% |

Total observed long-task duration also crosses the repeated 20% threshold. These totals include authorized ongoing animation and must not be described as startup-only work or idle work.

| Condition | Baseline total long-task ms | Candidate total long-task ms | Change | Candidate runs >20% |
| --- | ---: | ---: | ---: | ---: |
| Atlas 1440×900 | 653.0 | 4424.0 | +577.5% | 3/3 |
| Atlas 390×844 | 543.0 | 4127.0 | +660.0% | 3/3 |
| Home 1440×900 | 563.0 | 4296.0 | +663.1% | 3/3 |
| Home 390×844 | 580.0 | 4267.0 | +635.7% | 3/3 |

## Requested resource bodies

Bytes below are primary medians. JavaScript and posters use encoded body bytes; models/textures use decoded body bytes so transport compression does not hide the authored payload. Complete transfer/header totals and every resource URL are retained.

| Condition | JavaScript baseline → candidate | Models baseline → candidate | Poster baseline → candidate | Candidate external textures |
| --- | ---: | ---: | ---: | ---: |
| Atlas 1440×900 | 211924 → 231809 | 192644 → 485724 | 34656 → 70534 | 0 |
| Atlas 390×844 | 211924 → 231809 | 192644 → 485724 | 29298 → 58790 | 0 |
| Home 1440×900 | 155463 → 173369 | 192644 → 485724 | 34656 → 70534 | 0 |
| Home 390×844 | 155463 → 173369 | 192644 → 485724 | 29298 → 58790 | 0 |

All four candidate overview model files total 485724 bytes, within 700,000. Candidate primary detail/simulation-named request paths: 0; failed primary requests: 0. Review the full pathname inventory in comparison.json. The two package manifests and eight detail GLB/poster files match the original baseline; dedicated detail source hashes are also recorded.

## Separate renderer and lifecycle diagnostics

Calls and triangles are actual `renderer.info.render` snapshots, with one injection/renderer and autoReset enabled. Active rates are observed render counts divided by actual two-second window durations, not a promise of 24fps delivery. The cap is at most 24fps, with one boundary-frame allowance. These diagnostic responses were patched and their timings/transfers do not enter primary medians.

| Condition | Maximum calls/render | Maximum triangles/render | Active fps range | Paused / dynamic reduced / hidden / offscreen GL draws | Initial reduced GL draws |
| --- | ---: | ---: | ---: | --- | ---: |
| Atlas 1440×900 | 131 | 18072 | 3.4–4.8 | 0 / 0 / 0 / 0 | 0 |
| Atlas 390×844 | 131 | 18072 | 9.8–12.4 | 0 / 0 / 0 / 0 | 0 |
| Home 1440×900 | 131 | 18072 | 7.3–9.9 | 0 / 0 / 0 / 0 | 0 |
| Home 390×844 | 131 | 18072 | 9.6–12.7 | 0 / 0 / 0 / 0 | 0 |

The baseline renderer was measured separately and its absent Pause control is not applicable. All candidate stopped-state windows settle for at least 500ms before observing two seconds. Hidden state is an emulated document visibility getter/event signal that keeps JavaScript runnable; it does not establish physical background-tab behavior. Offscreen checks use real scrolling and IntersectionObserver; the raw window records disclose any inert spacer used to obtain enough document scroll range. Initially reduced motion has separate fresh visits.

## Generation and preservation

Full and hub-only partial generation passed in disposable checkout `/tmp/atlas-v2-lighting-motion-generation-IX1TX6`. The full run checks six GLBs, sixteen posters, eight metadata entries and three district placements, exact reproduction of candidate bytes/metadata, and baseline detail preservation. The partial run checks unrequested metadata and all 19 unrequested asset byte hashes against saved full-generation snapshots. Nothing was copied back to the candidate. The checkout is retained for review.

Observed WebGL backend: `ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)`. The sustained active long-task occupancy and low observed frame delivery are material limits of this measured software backend. A 24fps maximum does not establish smoothness or low cost.

## Limits and raw evidence

After collection, separate work changed three project System View components and added SystemGraphConnectors, subsequently committed as `1848ef1`. The [integration comparison](integration/changes-from-measured.json) records those four source differences and the resulting three project HTML files plus their CSS. Atlas/Home HTML, every JavaScript bundle, all models and all posters remain byte-identical to the measured build. Browser coexistence verification is recorded separately in checks.json. The measurement covers the frozen manifests above; no project-page performance benchmark is claimed, and the measured inventory files remain intact.

This local headless Chromium/WebGL backend with CPU throttling is not a physical mobile GPU measurement. Three runs do not establish field distributions or statistical significance. Common observation wrappers add overhead. Playwright's reported default full-Chrome executable path can be absent while the installed headless-shell actually runs; the running browser version above is the observed version. Motion recordings, visual composition review and the repository regression suite are separate coordinator-owned evidence.

- [Baseline raw metrics](baseline/metrics.json), [candidate raw metrics](candidate/metrics.json), [machine-readable comparison](comparison.json).
- [Baseline inventory](baseline/inventory.json), [candidate frozen inventory](candidate/inventory.json), [candidate final inventory](candidate/inventory-after.json).
- [Generation audit](generation.json), [measurement method](README.md).

The final verification subsequently moved to a detached snapshot because the separate task continued changing tests, the smoke invocation and project labels. The snapshot reproduces the complete browser-tested source/build manifests exactly; 112 browser cases,49unit passes,13built pages and16smoke asset checks are recorded in [checks.json](checks.json). The original in-progress unit failure and the mixed-snapshot smoke attempt remain archived. This does not assert that later unrelated working-tree changes pass. The frozen preview is http://localhost:4328/explore/; [snapshot scope](integration/verification-snapshot.json).
