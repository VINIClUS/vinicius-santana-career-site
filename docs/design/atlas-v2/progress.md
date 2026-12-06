# Systems Atlas Visual Language V2 — implementation ledger

Base: `773022dee346f9e614b4b227aaf1b38fa721ec1c`. Branch: `feat/atlas-v2-blockout`.

User plan is the source of intent. The user approved the visual blockout checkpoint and authorized slices 2–4. The delivery remains local; no PR, merge, push or deployment.

- [x] Isolate worktree; preserve original checkout and documentation.
- [x] Read technical spec, visual guide, embedded JSON and concept board.
- [x] Baseline source inventory, unit tests and production build.
- [x] Baseline cold visits, browser captures and renderer metrics.
- [x] Shared authored layout, terrain, camera, lights/material/contact policy.
- [x] Three simple distinct landmarks and decorative origin; real four-GLB export/reload.
- [x] Partial generation preserving all details and SA-07 exclusions.
- [x] Atlas 2D/3D and Home desktop/mobile evidence, readable names.
- [x] Focused tests, build, smoke, browser suite, gallery verification.
- [x] Full generation in disposable checkout and compare details.
- [x] Candidate metrics and review package for visual approval.
- [x] User visual approval (required before slices 2–4): “aprovado”, 2026-09-12.

Scope rulings: Minimal HTML label sizing and anchor wiring are part of the first blockout because the first checkpoint requires readable names and shared framing. Advanced hover/selection contours and canvas/HTML activation parity remain slice 3. Shared light/renderer policy and Home integration belong here because shared composition is the core of slice 1. New API behavior will be covered by focused existing asset/browser tests; visual taste is reviewed from actual captures.

Preservation boundaries: existing detail factories and helpers retain their behavior; new overview factories use their own materials/helpers. Runtime never imports procedural landmark factories or Three.js through initial metadata. World factory owns only presentation, accepting already-loaded models and authored parameters.

Documentation lookup: Context7 resolve-library-id attempted for Three.js, but monthly quota exhausted. Official Three.js docs and installed r183 sources are the fallback.

Camera calibration: the new actual-rectangle browser test reproduced the old limits cutting Infrastructure at 320px (left -2.77 CSS px), then detected CnesData/LimnoPulse label overlap. Desktop useful frustum now has a 3:2 area with space below Infrastructure; authored limits are ±10° horizontal/±3° vertical, zoom 0.9–1.1. Mobile limits are ±5°/±2.5°, zoom 0.9–1.05. CnesData and LimnoPulse anchors were moved into calm adjacent space. Tests retain canvas behavior assertions from the base; coordinate fixtures target model bounds rather than old label offsets. No controller interface changed.

Independent review: no blocking slice 1 findings. Keyed model loading adopted to avoid dependence on registry order. Full generation and the final camera/anchor refresh reproduced all 22 assets and complete metadata byte for byte; all detail outputs and sources were preserved. The disposable generation checkout was removed after verification.

Blockout verification: 46 unit tests passed (one intentional build-only skip), build and smoke passed, all 89 browser tests passed without retries, and gallery verification passed. Candidate scene-complete medians improved 17.2–26.0%; long-task totals improved 34.1–46.3%. Per-render calls fell from 727 to 59 and triangles from 23,582 to 3,588, with zero idle draws. JavaScript transfer increased 4.8–5.7%; poster transfer increased 50.5–59.9%, remaining within the explicit byte budgets. These are the approved blockout results, not the refined final delivery. See [validation.md](validation.md) and [comparison.md](comparison.md).

Checkpoint approved: [review.html](review.html) presents the approved blockout against the baseline. The user authorized continuation with “aprovado”. Existing candidate captures and measurements remain the blockout record; the final iteration will use a separate evidence directory. No PR, merge or deployment is authorized.

- [x] Slice 2: refine visible landmark details; group decoration by material/region; preserve semantic IDs and detail assets.
- [x] Slice 3: region contours and isolated hit tests; independent hover/focus/selection; canvas activation through native HTML links.
- [ ] Slice 4: final Home/resilience verification, real captures and first-frame parity (including initial fragment), comparable budgets and review.

Visual quality reopened: user says assets are worse than current baseline. Prior technical checks remain valid for the rejected source snapshot, not visual acceptance. Candidate benchmarks stopped before starting; fresh baseline preserved. Rework the three landmarks with richer technical forms/materials/site detail; preserve existing shared composition and interaction contracts. No new approval required to correct this already-authorized work. Ask optional direction; default to richer landmarks in the new territory if no preference arrives.

User steering: “Partir dos assets atuais e evoluir aos poucos”. Stop broad redesign. Restore original 773022d asset identities and apply minimal craftsmanship/site integration; retain shared composition and verified interactions. Root reverted its experimental lighting/palette/contact changes to the reviewed composition; landmark agent preserves its alternative in scratch and pivots to baseline factories. This newer user direction overrides conflicting original requests for radical new silhouettes.

Latest user steering (supersedes previous entry): “Na verdade partir do novo território com maquetes mais ricas, próximas da referência parece melhor”. Resume rich new-landmark revision from saved scratch, not baseline port. Root restores the neutral-warm shared lighting/contact work. User explicitly chose this direction; no further confirmation needed before implementation.
