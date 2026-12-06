# Atlas V2 performance comparison

The scene-time and long-task regression gate passed. Candidate median scene-complete
time was 17.2–26.0% lower across the four conditions; total long-task duration
was 34.1–46.3% lower. The explicit review gate applies to those two metrics.
None of the twelve candidate visits exceeded its baseline condition's median
by 20% for either metric.

[comparison.json](comparison.json) retains medians, every gate calculation,
request checks and final integrity checks. Individual timings, resources and
renderer snapshots remain in [baseline/metrics.json](baseline/metrics.json)
and [candidate/metrics.json](candidate/metrics.json).

Each cell below is **baseline → candidate**. Times are milliseconds and each
value is the median of three sequential cold visits. Desktop is 1440×900;
mobile is 390×844. Long-task count and maximum duration are reported alongside
the total duration.

| Condition | DCL | FCP | HTML/CTA layout observation | Poster load event | Complete scene | Long-task total | Long-task count/max |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Atlas 1440 | 435 → 345.3 | 340 → 332 | 132.6 → 121.4 | 316.2 → 285.3 | 1515.7 → 1221.2 | 1145 → 755 | 6/578 → 4/342 |
| Atlas 390 | 420.9 → 319.8 | 292 → 264 | 166.4 → 124.2 | 283.1 → 259.7 | 1441.2 → 1108.9 | 842 → 552 | 5/420 → 4/209 |
| Home 1440 | 455.6 → 361.3 | 428 → 380 | 122.6 → 125.4 | 399.5 → 357.8 | 1315.5 → 1089.8 | 1002 → 538 | 5/428 → 3/289 |
| Home 390 | 425 → 343.4 | 396 → 332 | 128.9 → 120 | 391.6 → 325.5 | 1396.3 → 1033.4 | 905 → 519 | 5/433 → 3/275 |

All 24 primary visits loaded their poster, reached the complete 3D ready state
and had no uncaught browser errors or failed requests. At DCL, all headings and
primary CTAs had visible CSS, nonzero dimensions and viewport intersection.
DCL/FCP are usable-HTML proxies: the early layout observation can precede paint
and is **not** the moment pixels became visible. Mobile visits scroll the
visual panel into view immediately after DCL, identically in both builds.

Transfers below are decimal bytes. Transfer includes response headers; body is
encoded body size. The JavaScript body column also records decoded size.

| Condition | JS transfer | JS body/decoded | Models transfer/body | Poster transfer/body |
| --- | ---: | ---: | ---: | ---: |
| Atlas 1440 | 214324 → 224548 | 211924/793096 → 222448/826115 | 193844/192644 → 180596/179396 | 34956/34656 → 55912/55612 |
| Atlas 390 | 214324 → 224548 | 211924/793096 → 222448/826115 | 193844/192644 → 180596/179396 | 29598/29298 → 44536/44236 |
| Home 1440 | 157563 → 166559 | 155463/609385 → 165059/639943 | 193844/192644 → 180596/179396 | 34956/34656 → 55912/55612 |
| Home 390 | 157563 → 166559 | 155463/609385 → 165059/639943 | 193844/192644 → 180596/179396 | 29598/29298 → 44536/44236 |

The candidate adds 4.8% JavaScript transfer on Atlas and 5.7% on Home. Model
transfer decreases by 6.8%. Poster transfer increases by 59.9% on desktop and
50.5% on mobile; final poster bodies are 55,612 and 44,236 bytes. These are
recorded costs of the new composition despite the lower scene/long-task times.

Separate diagnostics observed **727 → 59 calls** and **23,582 → 3,588 triangles
per render**, the same at both sizes and on both routes (91.9% and 84.8%
reductions). Atlas produced one observed render and Home two in each diagnostic
visit. Those are snapshots of actual `renderer.info.render` after the original
render call, with `autoReset=true`. Diagnostic response interception was excluded
from all timing and transfer medians.

Every baseline and candidate visit recorded **zero GL draws in the two-second
idle window**, including the separate diagnostic visits. Accumulated GL draw
counts are retained separately and are not used as per-frame renderer counts.

The script SHA256 is identical
(`3d094f25eef896bf132f48c496f08a56e83c730063d35f490fe6ebb74b865e90`), as are Chromium 153.0.8010.12,
Node/host environment, locked dependencies, Astro configuration and profile:
10 Mbps down, 1 Mbps up, 40 ms latency, CPU ×4, cache cleared/disabled, DPR 1.
The baseline finished before the candidate started; neither benchmark ran
concurrently with builds, tests or other browser measurements. The raw
`executablePath` is Playwright's full-Chrome default; the installed headless
shell was used. Browser version was observed from the running browser.
SwiftShader and three local samples do not establish physical-mobile or
production guarantees.

Request checks found only the four overview GLBs and overview posters in every
primary visit. There were **zero detail/failure model/poster requests and zero
project-detail entrypoint or explicitly named simulation-script requests** in
both builds. The exact checked paths are retained in the JSON; this is request
isolation evidence, not a claim about every symbol in shared JavaScript chunks.

After measurement, all **135 source hashes** and **72 build hashes** still matched the
candidate inventory. All **17 measured-route/resource response bodies** also matched those
built artifacts. No product source, assets or tests were edited during this run.
