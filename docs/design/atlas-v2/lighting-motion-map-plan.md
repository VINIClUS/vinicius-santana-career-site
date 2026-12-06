# Lighting, movement and terrain refinement

The user judged the rich revision “muito melhor” and requested another round adding lighting and movement, followed by map improvement toward the visual reference. Continue locally in `.worktrees/atlas-v2`, preserving the rich checkpoint in `revision/`. No PR, merge, push, deploy or dependency changes.

## Binding intent

Keep the new territory and richer maquettes. Preserve names, routes, evidence/status, resume, CNAME/domain, canonical navigation, selection controller interfaces, Home hero/caption/CTA and all detail-* sources/assets. Exactly three destinations; decorative00; no inter-project traffic or simulation. Keep initial poster/first complete frame composition/camera/anchors matched. Preserve native canvas/link activation, independent selection/hover/focus,44px targets,14px names, camera limits, pan-y,2D selection and fallback.

The latest request explicitly authorizes ambient movement and local lighting, overriding the earlier no-animation/zero-visible-idle-render requirement. Do not claim zero draws for visible running animation. Keep zero draws while paused, reduced-motion, hidden or offscreen after settling; tear down all schedulers/resources exactly once. Add an accessible Pause motion/Resume motion utility to moving Atlas/Home presentations; retain the single discovery CTA and no Home district selection. Respect prefers-reduced-motion initially and on changes. Cap decorative animation at24fps. Keep models/textures≤700000bytes, calls/frame≤150, triangles≤100000 and no detail/simulation requests; compare measured costs honestly.

## Task A — scene art and map (root)

Add restrained emissive fixture surfaces and at most three local point lights in the shared world, no postprocessing/new textures. Add explicit presentation-only motion metadata to fan rotors, complete buoy groups and sparse water ripples. Authored t=0 remains the poster pose. Then enrich the shared map with low terraced relief, irregular fine contours, sparse grouped trees/rocks, and cohesive land between regions. Follow reference atmosphere without dense forest, fictitious traffic or obscured names. Keep terrain deterministically authored and cached per layout with clear ownership. Generate all affected overview assets through real GLB export/reload pipeline, preserve details.

## Task B — ambient movement and lifecycle (delegated)

Implement a small typed ambient-motion helper, integrate with Atlas and Home, add pause controls, and change only tests whose old zero-idle contract now conflicts with authorized motion. Test genuine visible movement, zero draws when paused/reduced/offscreen/hidden, resume, first-frame static pose, no navigation changes, and disposal/cancellation. Root owns assets/world/authoring; agent owns renderer/preview/newmotionhelper/utilitymarkupCSS/relevanttests. Shared metadata contract is in its brief.

## Task C — verification and evidence

Inspect real desktop/mobile Atlas/Home, include short screen recordings or frame comparisons showing movement. Run appropriate regression suite, build/smoke/browser/gallery, generation checks and sequential comparable measurements only after new code is frozen. Capture calls/triangles for light/motion states and separate2s windows for active animation vs paused/reduced/hidden. Update report and review page; obtain independent code review of changed scope. Preserve earlier approved/rejected evidence and label scope changes. No further permission needed to implement requested refinements.
