# Atlas V2 generation verification

Full generation and the final export refresh passed. All six GLBs, all sixteen
WebPs and every generated metadata field match the frozen candidate. The
source overlays, command output and SHA256 hashes are recorded in
[generation.json](generation.json).

The complete generator first reproduced the snapshot captured at
`2026-09-12T15:33:43.343Z`. After the authored framing, interaction-limit and
label-anchor corrections passed their browser checks, the final snapshot at
`2026-09-12T15:42:51.525Z` was refreshed for CnesData, LimnoPulse and overview.
The changed authoring fields were limited to camera frustum, interaction limits
and the two label anchors. World assembly, landmark generation and all other
generator sources remained identical to the full-generation snapshot.

The audit used disposable worktree `/tmp/atlas-v2-full-generation-6YgOTS`, based
on `773022dee346f9e614b4b227aaf1b38fa721ec1c`. Only the candidate generator,
authoring, world assembly and scene metadata/type files were overlaid. Public
assets and generated metadata were copied as a fixed candidate snapshot, and
the existing unchanged `node_modules` was symlinked. No generated file was
copied back to the candidate. The disposable worktree was removed after all
comparisons passed; removal and final source-snapshot equality are recorded in
the JSON report.

| Check | Result |
| --- | --- |
| `rtk npm run assets:generate` | Passed in 10.15 seconds; all eight scene entries generated |
| Six GLBs against candidate snapshot | All byte-identical |
| Sixteen WebPs against candidate snapshot | All byte-identical; therefore no decoded pixel differences |
| Complete generated metadata against snapshot | Exact equality; no field differences |
| `detail-cnesdata.glb`, `detail-infrastructure.glb` against baseline | Both byte-identical |
| CnesData, Infrastructure and failed-Infrastructure poster pairs against baseline | All six byte-identical; no decoded pixel differences |
| All three detail/failure metadata entries against baseline | Exact equality |
| `rtk npm run assets:generate -- hub` | Passed in 1.51 seconds |
| Unrequested metadata after hub-only generation | Every field retained for all seven unrequested entries, including both overview layouts |
| Injected retired metadata and district placements | Removed by the existing partial-generation sanitizer |
| Exact asset and metadata inventory before/full/partial | Six GLBs, sixteen WebPs, eight metadata entries; only CnesData, LimnoPulse and Infrastructure placements |
| Final `rtk npm run assets:generate -- district-cnesdata district-limnopulse overview` | Passed in 2.77 seconds; all 22 asset files and complete metadata match the frozen candidate |
| Final model label anchors | CnesData `[0.3, 0.06, 4]`, LimnoPulse `[-2.4, 0.06, -5.8]`, Infrastructure `[1.4, 0.06, 3]`; all match authoring |
| Final desktop/mobile interaction metadata | Exact equality with authored horizontal/vertical limits and min/max zoom |
| Final `rtk npm run assets:generate -- hub` | Passed in 1.41 seconds; all seven unrequested entries retain every field, including final overview interaction metadata |

The partial run deliberately injected `district-public-health`,
`district-observability`, `home-globe` and `work-cnesdata` metadata entries and
retired district placements in the disposable checkout. It did not inject
retired files. The complete directory listing independently verifies that no
retired assets exist or were generated.

The generator uses bundled Chromium headless shell 153.0.8010.12 with
`--use-angle=swiftshader` and `--enable-webgl`. Byte identity is the result of this recorded local run,
not a guarantee that every GPU/browser version produces identical pixels.
The reusable [check-generation.mjs](check-generation.mjs) records decoded
pixel-difference counts if WebP bytes differ and leaves outputs available for
review instead of accepting or copying them silently. The focused
[refresh-generation.mjs](refresh-generation.mjs) verifies later camera and
anchor changes in that retained checkout before cleanup.
