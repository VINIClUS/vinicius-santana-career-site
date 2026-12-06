# Systems Atlas V2 baseline

Captured from `773022dee346f9e614b4b227aaf1b38fa721ec1c` before product edits.
The built files are frozen at `/tmp/atlas-v2-baseline-773022d/dist` and served
through Astro Preview on port 4321. [inventory.json](inventory.json) records
SHA256 hashes and byte sizes for 132 source files and 73 built files, including
the detail GLBs/posters, CNAME, resume, content, package files and configuration.
The source diff was empty when this inventory and build were captured.

`rtk npm test` passed typechecks and 43 tests; one build-only asset test was
intentionally skipped. `rtk npm run build` passed and built 13 pages. It emitted
the existing warning about a minified chunk larger than 500 kB.

## Comparable performance baseline

[metrics.json](metrics.json) retains all 12 primary visits, their individual
resources and observations, plus four separate renderer diagnostic visits.
Measurements ran sequentially from 15:21:22 to 15:22:50 UTC on 2026-09-12,
before candidate measurements. Each primary condition has three fresh browser
contexts with cache disabled and cleared, 10 Mbps download, 1 Mbps upload,
40 ms latency and 4x CPU slowdown. Throughput uses decimal Mbps. Chromium is
153.0.8010.12 on the same Linux host, with device scale factor 1. The WebGL
backend is ANGLE SwiftShader, not a physical mobile GPU.

The raw report's `browser.executablePath` is Playwright's default full-Chrome
path, not the executable selected by its headless launcher. This environment
has `chromium_headless_shell-1243` installed; the reported browser version
comes from the running browser and is 153.0.8010.12.

The values below are medians. Times are milliseconds; transferred values are
decimal bytes. DCL and FCP are proxies for initial usable HTML, supported by
the DCL observation that the heading and primary CTA have visible CSS,
nonzero bounds and viewport intersection in all visits. The separately
recorded early layout observation can precede FCP and must not be described
as the time pixels became visible. On mobile, the visual panel is scrolled
into view immediately after DCL to activate Home's deferred preview.

| Route | Viewport | DCL | FCP | Scene complete | JS transfer / body | Model transfer / body | Poster transfer / body | Long tasks: count / total / max |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Atlas | 1440 x 900 | 435.0 | 340 | 1515.7 | 214324 / 211924 | 193844 / 192644 | 34956 / 34656 | 6 / 1145 / 578 |
| Atlas | 390 x 844 | 420.9 | 292 | 1441.2 | 214324 / 211924 | 193844 / 192644 | 29598 / 29298 | 5 / 842 / 420 |
| Home | 1440 x 900 | 455.6 | 428 | 1315.5 | 157563 / 155463 | 193844 / 192644 | 34956 / 34656 | 5 / 1002 / 428 |
| Home | 390 x 844 | 425.0 | 396 | 1396.3 | 157563 / 155463 | 193844 / 192644 | 29598 / 29298 | 5 / 905 / 433 |

Every primary visit reached the real 3D ready state and loaded its poster with
nonzero natural dimensions (desktop 1200 x 800, mobile 720 x 900). Every visit
recorded **zero GL draw calls during its two-second idle window**. The window
begins after both load + 3 seconds and ready + 0.5 seconds.

Exact `renderer.info.render` was measured separately: every captured render
had **727 calls and 23,582 triangles** at both sizes and on both routes.
Atlas produced one observed render per diagnostic visit; Home produced two.
The diagnostic wraps the unique production WebGLRenderer constructor's
`render` assignment, takes the counters after the original call, and verifies
`info.autoReset === true`. It modifies only browser responses during those
diagnostic visits. Their network timings and transfer sizes are excluded from
the primary medians because interception can bypass network throttling.
Accumulated GL draw totals are retained separately and are never used as
per-frame renderer counts. No product diagnostics global was added.

## Visual evidence

[captures.json](captures.json) records 12 cases, full image-load observations,
canvas/state assertions, page overflow, and panel-relative label geometry.
Every recorded project/hub label lies inside its panel. All cases have
viewport, full-page, full-panel and panel-centered viewport screenshots.
These use the unmodified built JavaScript and no response interception.

| State | Desktop panel | Mobile panel |
| --- | --- | --- |
| Atlas 3D | [1440](atlas-3d-panel-1440x900.png) | [390](atlas-3d-panel-390x844.png) |
| Atlas static 2D | [1440](atlas-2d-panel-1440x900.png) | [390](atlas-2d-panel-390x844.png) |
| CnesData selected in 3D | [1440](atlas-3d-selected-cnesdata-panel-1440x900.png) | [390](atlas-3d-selected-cnesdata-panel-390x844.png) |
| Same selection after View 2D | [1440](atlas-2d-selected-cnesdata-panel-1440x900.png) | [390](atlas-2d-selected-cnesdata-panel-390x844.png) |
| Home 3D | [1440](home-3d-panel-1440x900.png) | [390](home-3d-panel-390x844.png) |
| Home static poster | [1440](home-poster-panel-1440x900.png) | [390](home-poster-panel-390x844.png) |

Initial viewport examples: [Atlas desktop](atlas-3d-viewport-1440x900.png),
[Atlas mobile](atlas-3d-viewport-390x844.png),
[Home desktop](home-3d-viewport-1440x900.png), and
[Home mobile](home-3d-viewport-390x844.png). The mobile Atlas panel extends
below the initial viewport; the full-panel and panel-centered captures show
its complete bounds without changing the page's native geometry.

## Reproduction

Use the same scripts, machine and Chromium build for the candidate. Do not
run measurements concurrently with other browser measurements or builds.

```sh
rtk proxy env ASTRO_PREVIEW_BACKGROUND=1 npm run preview -- --outDir /tmp/atlas-v2-baseline-773022d/dist --host 127.0.0.1 --port 4321 --ignore-lock
rtk node docs/design/atlas-v2/measure.mjs http://127.0.0.1:4321/ docs/design/atlas-v2/baseline/metrics.json 773022dee346f9e614b4b227aaf1b38fa721ec1c
rtk node docs/design/atlas-v2/capture-blockout.mjs http://127.0.0.1:4321/ docs/design/atlas-v2/baseline 773022dee346f9e614b4b227aaf1b38fa721ec1c
```

The raw report describes observation limits and records browser, host, source
commit and measurement-script hash. Three local visits characterize this
build and profile; they are not a production performance guarantee.
