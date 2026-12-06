# Preserved candidate performance review

This review uses the preserved `lighting-motion-final-focus-round2` run. Its 12 primary visits passed readiness, active animation and byte checks, but the overall measurement failed dynamic reduced-motion control-state checks in all four conditions. The original metrics remain unchanged. The separate production probe reproduced missing native media-query events even without response interception or CPU/network throttling; patched scene inspection also found the animated pose was not reset. A runtime fix and a new frozen candidate run are separate work.

## Repeated loading regression

Scene completion regressed above 20% in every condition, with all three candidate samples exceeding 1.2× their baseline median. This is an explicit review item. Render and byte budgets do not override it. All values below are primary medians in milliseconds, using the same measurement script `d0984271f5080cefd9eec2341ab5a3479e03c3d8554c5c949ba97b9f0babcf87`.

| Condition | Scene ready baseline → candidate | Repeated change | Last model response baseline → candidate | Last model → ready baseline → candidate |
| --- | ---: | ---: | ---: | ---: |
| Atlas 1440×900 | 1128.0 → 1520.7 | +34.8% (3/3) | 823.1 → 1049.0 | 314.5 → 452.1 |
| Atlas 390×844 | 1103.9 → 1436.4 | +30.1% (3/3) | 784.2 → 994.9 | 317.7 → 422.4 |
| Home 1440×900 | 1074.5 → 1415.2 | +31.7% (3/3) | 803.6 → 1038.7 | 268.8 → 381.2 |
| Home 390×844 | 1058.7 → 1385.5 | +30.9% (3/3) | 784.9 → 1019.1 | 273.8 → 375.2 |

The four overview GLBs grow from 192,644 to 485,724 bytes (+293,080; +152.1%). At the shared decimal 10Mbps profile, those extra bytes alone correspond to approximately 234.5ms of transfer time. Observed last-model-response medians move later by 210.7–235.1ms, consistent with download cost explaining a large share of the regression. This boundary also includes resource scheduling and earlier page work; it is not a pure network timer.

After the last model response, the median interval to ready increases by 101.4–137.6ms. Both the interval before the first GL call and the final draw-to-ready interval are reported below. They include model parsing, world assembly, material/shader setup, draw submission and observer scheduling without distinguishing each contribution. Timing medians are not additive, and earlier model work can overlap later downloads. The evidence supports download plus added post-transfer work; it cannot independently assign milliseconds to lighting, terrain or animation. The richer assets and ambient movement were requested, so the tradeoff is assessed against the original main baseline explicitly.

| Condition | Model → first GL baseline → candidate | First GL → ready baseline → candidate | FCP baseline → candidate | HTML/CTA layout baseline → candidate | Poster response baseline → candidate |
| --- | ---: | ---: | ---: | ---: | ---: |
| Atlas 1440×900 | 234.1 → 338.6 | 86.4 → 105.2 | 276.0 → 272.0 | 117.3 → 115.9 | 136.2 → 168.0 |
| Atlas 390×844 | 230.4 → 324.3 | 86.3 → 96.9 | 240.0 → 236.0 | 118.6 → 116.0 | 131.0 → 159.0 |
| Home 1440×900 | 186.8 → 281.7 | 90.2 → 101.6 | 340.0 → 328.0 | 118.0 → 115.8 | 136.4 → 163.4 |
| Home 390×844 | 194.0 → 268.0 | 85.8 → 103.2 | 288.0 → 288.0 | 116.0 → 113.7 | 131.1 → 155.2 |

## Phase-separated primary long tasks

Long-task duration is partitioned across nonoverlapping observed boundaries. Counts refer to overlapping tasks; a boundary-crossing task may appear in two counts while its duration is divided without duplication. Phase medians can come from different visits. Startup and ongoing animation are separate workloads.

| Condition | Phase | Long-task ms baseline → candidate | Overlap count baseline → candidate | Candidate phase occupied |
| --- | --- | ---: | ---: | ---: |
| Atlas 1440×900 | navigationThroughModelResponses | 183.0 → 176.0 | 2.0 → 2.0 | 17.1% |
| Atlas 1440×900 | postModelBeforeFirstDraw | 149.3 → 299.6 | 2.0 → 2.0 | 88.5% |
| Atlas 1440×900 | firstDrawThroughReady | 86.4 → 105.2 | 1.0 → 1.0 | 100.0% |
| Atlas 1440×900 | readyBeforeActiveWindow | 249.3 → 1908.9 | 1.0 → 9.0 | 96.6% |
| Atlas 1440×900 | activeWindow | 0.0 → 1858.0 | 0.0 → 10.0 | 85.7% |
| Atlas 390×844 | navigationThroughModelResponses | 162.0 → 160.0 | 2.0 → 2.0 | 16.2% |
| Atlas 390×844 | postModelBeforeFirstDraw | 151.5 → 283.5 | 2.0 → 2.0 | 88.0% |
| Atlas 390×844 | firstDrawThroughReady | 86.3 → 96.9 | 1.0 → 1.0 | 100.0% |
| Atlas 390×844 | readyBeforeActiveWindow | 138.3 → 1695.8 | 1.0 → 22.0 | 89.7% |
| Atlas 390×844 | activeWindow | 0.0 → 1729.0 | 0.0 → 25.0 | 86.1% |
| Home 1440×900 | navigationThroughModelResponses | 164.0 → 152.0 | 1.0 → 1.0 | 14.6% |
| Home 1440×900 | postModelBeforeFirstDraw | 72.6 → 261.1 | 1.0 → 2.0 | 92.7% |
| Home 1440×900 | firstDrawThroughReady | 90.2 → 101.6 | 1.0 → 1.0 | 100.0% |
| Home 1440×900 | readyBeforeActiveWindow | 223.7 → 1800.5 | 2.0 → 19.0 | 93.0% |
| Home 1440×900 | activeWindow | 0.0 → 1805.0 | 0.0 → 22.0 | 88.3% |
| Home 390×844 | navigationThroughModelResponses | 155.0 → 153.0 | 1.0 → 1.0 | 15.0% |
| Home 390×844 | postModelBeforeFirstDraw | 136.1 → 249.9 | 2.0 → 2.0 | 93.2% |
| Home 390×844 | firstDrawThroughReady | 85.8 → 103.2 | 1.0 → 1.0 | 100.0% |
| Home 390×844 | readyBeforeActiveWindow | 209.9 → 1742.5 | 2.0 → 22.0 | 90.6% |
| Home 390×844 | activeWindow | 0.0 → 1719.0 | 0.0 → 25.0 | 84.3% |

## Active animation cost

Primary accumulated GL draws are not renderer calls per frame. The active candidate intentionally keeps rendering, while the static baseline stays idle. Actual diagnostic snapshots remained within 131 calls/render and 18,072 triangles/render; the cap is at most 24fps, with one boundary-frame allowance. The measured rates below describe this throttled headless backend, not physical mobile hardware or guaranteed animation smoothness.

| Condition | Primary 2s GL draws baseline → candidate | Diagnostic active fps range | Primary active long-task ms baseline → candidate |
| --- | ---: | ---: | ---: |
| Atlas 1440×900 | 0 → 1441 | 4.9–5.1 | 0.0 → 1858.0 |
| Atlas 390×844 | 0 → 3406 | 11.3–12.2 | 0.0 → 1729.0 |
| Home 1440×900 | 0 → 3013 | 9.5–10.6 | 0.0 → 1805.0 |
| Home 390×844 | 0 → 3406 | 10.4–11.8 | 0.0 → 1719.0 |

Only patched diagnostic visits supply exact per-render rates/counters; their timing and transfer results are excluded from the primary tables. Paused/reduced/hidden/offscreen windows all had zero GL draws, but the dynamic reduced-motion control failure and missing authored reset keep the first candidate unaccepted. Initial reduced-motion visits passed. Hidden state is a diagnostic getter/event emulation and offscreen state uses real scrolling, with spacer use recorded per window.

## Preserved evidence and disposition

- [Raw candidate metrics](metrics.json), [frozen source/build inventory](inventory.json), [matching post-run inventory](inventory-after.json), [machine-readable phase analysis](performance-review.json).
- [Fresh baseline metrics](../baseline/metrics.json), [minimal native MQL diagnostic](../mql-diagnostic.json), [production native MQL diagnostic](../production-mql-diagnostic.json).

Three local cold samples establish this repeatable observation only. No sample was discarded or merged with an earlier visual iteration. The repeated >20% threshold remains a review item with the richer-scene tradeoff documented; a runtime correction must be verified and measured against a new source/build freeze. The generation audit is still pending its quiet window.
