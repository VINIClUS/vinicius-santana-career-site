# Corrected candidate performance review

This review uses the corrected frozen `lighting-motion-native-preference` run. All 12 primary and eight diagnostic visits passed their recorded readiness, animation, resource, render-budget and lifecycle assertions. The earlier failed candidate and native preference diagnosis remain preserved separately in [candidate-before-mql-fix](../candidate-before-mql-fix/). Performance thresholds and structural/functional acceptance are reported separately.

## Repeated loading regression

Scene completion regressed above 20% in every condition, with all three candidate samples exceeding 1.2× their baseline median. This is an explicit review item. Render and byte budgets do not override it. All values below are primary medians in milliseconds, using the same measurement script `d0984271f5080cefd9eec2341ab5a3479e03c3d8554c5c949ba97b9f0babcf87`.

| Condition | Scene ready baseline → candidate | Repeated change | Last model response baseline → candidate | Last model → ready baseline → candidate |
| --- | ---: | ---: | ---: | ---: |
| Atlas 1440×900 | 1128.0 → 1566.2 | +38.8% (3/3) | 823.1 → 1076.9 | 314.5 → 492.5 |
| Atlas 390×844 | 1103.9 → 1563.7 | +41.7% (3/3) | 784.2 → 1056.8 | 317.7 → 506.9 |
| Home 1440×900 | 1074.5 → 1545.0 | +43.8% (3/3) | 803.6 → 1095.6 | 268.8 → 449.4 |
| Home 390×844 | 1058.7 → 1616.8 | +52.7% (3/3) | 784.9 → 1132.1 | 273.8 → 511.1 |

The four overview GLBs grow from 192,644 to 485,724 bytes (+293,080; +152.1%). At the shared decimal 10Mbps profile, those extra bytes alone correspond to approximately 234.5ms of transfer time. Observed last-model-response medians move later by 253.8–347.2ms, consistent with download cost explaining a large share of the regression. This boundary also includes resource scheduling and earlier page work; it is not a pure network timer.

After the last model response, the median interval to ready increases by 178.0–237.3ms. Both the interval before the first GL call and the final draw-to-ready interval are reported below. They include model parsing, world assembly, material/shader setup, draw submission and observer scheduling without distinguishing each contribution. Timing medians are not additive, and earlier model work can overlap later downloads. The evidence supports download plus added post-transfer work; it cannot independently assign milliseconds to lighting, terrain or animation. The richer assets and ambient movement were requested, so the tradeoff is assessed against the original main baseline explicitly.

| Condition | Model → first GL baseline → candidate | First GL → ready baseline → candidate | FCP baseline → candidate | HTML/CTA layout baseline → candidate | Poster response baseline → candidate |
| --- | ---: | ---: | ---: | ---: | ---: |
| Atlas 1440×900 | 234.1 → 379.8 | 86.4 → 112.7 | 276.0 → 288.0 | 117.3 → 119.8 | 136.2 → 169.7 |
| Atlas 390×844 | 230.4 → 386.8 | 86.3 → 120.1 | 240.0 → 252.0 | 118.6 → 121.9 | 131.0 → 158.4 |
| Home 1440×900 | 186.8 → 325.9 | 90.2 → 123.5 | 340.0 → 408.0 | 118.0 → 126.0 | 136.4 → 173.2 |
| Home 390×844 | 194.0 → 376.0 | 85.8 → 132.4 | 288.0 → 344.0 | 116.0 → 125.6 | 131.1 → 166.7 |

## Phase-separated primary long tasks

Long-task duration is partitioned across nonoverlapping observed boundaries. Counts refer to overlapping tasks; a boundary-crossing task may appear in two counts while its duration is divided without duplication. Phase medians can come from different visits. Startup and ongoing animation are separate workloads.

| Condition | Phase | Long-task ms baseline → candidate | Overlap count baseline → candidate | Candidate phase occupied |
| --- | --- | ---: | ---: | ---: |
| Atlas 1440×900 | navigationThroughModelResponses | 183.0 → 198.0 | 2.0 → 2.0 | 18.3% |
| Atlas 1440×900 | postModelBeforeFirstDraw | 149.3 → 329.3 | 2.0 → 2.0 | 85.8% |
| Atlas 1440×900 | firstDrawThroughReady | 86.4 → 112.7 | 1.0 → 1.0 | 100.0% |
| Atlas 1440×900 | readyBeforeActiveWindow | 249.3 → 1889.9 | 1.0 → 7.0 | 96.6% |
| Atlas 1440×900 | activeWindow | 0.0 → 1904.0 | 0.0 → 9.0 | 86.8% |
| Atlas 390×844 | navigationThroughModelResponses | 162.0 → 187.0 | 2.0 → 2.0 | 18.1% |
| Atlas 390×844 | postModelBeforeFirstDraw | 151.5 → 337.0 | 2.0 → 2.0 | 85.8% |
| Atlas 390×844 | firstDrawThroughReady | 86.3 → 120.1 | 1.0 → 1.0 | 100.0% |
| Atlas 390×844 | readyBeforeActiveWindow | 138.3 → 1653.9 | 1.0 → 15.0 | 92.6% |
| Atlas 390×844 | activeWindow | 0.0 → 1829.0 | 0.0 → 22.0 | 87.9% |
| Home 1440×900 | navigationThroughModelResponses | 164.0 → 219.0 | 1.0 → 1.0 | 20.0% |
| Home 1440×900 | postModelBeforeFirstDraw | 72.6 → 304.0 | 1.0 → 2.0 | 93.3% |
| Home 1440×900 | firstDrawThroughReady | 90.2 → 123.5 | 1.0 → 1.0 | 100.0% |
| Home 1440×900 | readyBeforeActiveWindow | 223.7 → 1838.5 | 2.0 → 15.0 | 94.8% |
| Home 1440×900 | activeWindow | 0.0 → 1856.0 | 0.0 → 15.0 | 90.1% |
| Home 390×844 | navigationThroughModelResponses | 155.0 → 197.0 | 1.0 → 1.0 | 18.0% |
| Home 390×844 | postModelBeforeFirstDraw | 136.1 → 350.9 | 2.0 → 2.0 | 93.3% |
| Home 390×844 | firstDrawThroughReady | 85.8 → 132.4 | 1.0 → 1.0 | 100.0% |
| Home 390×844 | readyBeforeActiveWindow | 209.9 → 1759.0 | 2.0 → 15.0 | 95.5% |
| Home 390×844 | activeWindow | 0.0 → 1789.0 | 0.0 → 15.0 | 88.4% |

## Active animation cost

Primary accumulated GL draws are not renderer calls per frame. The active candidate intentionally keeps rendering, while the static baseline stays idle. Actual diagnostic snapshots remained within 131 calls/render and 18,072 triangles/render; the cap is at most 24fps, with one boundary-frame allowance. The measured rates below describe this throttled headless backend, not physical mobile hardware or guaranteed animation smoothness.

| Condition | Primary 2s GL draws baseline → candidate | Diagnostic active fps range | Primary active long-task ms baseline → candidate |
| --- | ---: | ---: | ---: |
| Atlas 1440×900 | 0 → 1310 | 3.4–4.8 | 0.0 → 1904.0 |
| Atlas 390×844 | 0 → 3013 | 9.8–12.4 | 0.0 → 1829.0 |
| Home 1440×900 | 0 → 2096 | 7.3–9.9 | 0.0 → 1856.0 |
| Home 390×844 | 0 → 2096 | 9.6–12.7 | 0.0 → 1789.0 |

Only patched diagnostic visits supply exact per-render rates/counters; their timing and transfer results are excluded from the primary tables. Paused/reduced/hidden/offscreen windows all had zero GL draws, and corrected dynamic reduced-motion controls reported the disabled reduced state. Initial reduced-motion visits passed. Authored-pose restoration is covered by the coordinator’s independent runtime regression evidence; this measurement checks the recorded control and draw states. Hidden state is a diagnostic getter/event emulation and offscreen state uses real scrolling, with spacer use recorded per window.

## Evidence and performance disposition

- [Raw candidate metrics](metrics.json), [frozen source/build inventory](inventory.json), [matching post-run inventory](inventory-after.json), [machine-readable phase analysis](performance-review.json).
- [Fresh baseline metrics](../baseline/metrics.json), [minimal native MQL diagnostic](../mql-diagnostic.json), [production native MQL diagnostic](../production-mql-diagnostic.json).

Three local cold samples establish this repeatable observation only. No sample was discarded or merged with an earlier visual iteration. The repeated >20% threshold is explicitly triggered. The [independent performance disposition](../performance-disposition.md) accepted the richer-scene tradeoff after review, while preserving the material software-rendering limitation; this is not a numerical pass of the threshold. Corrected-candidate numbers above remain independently visible. The generation audit is reported separately in [generation.json](../generation.json).
