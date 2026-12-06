# Independent scoped review — native reduced-motion transition

Reviewed `motion-playback.mql-fix.diff`, Task B motion round3, current playback source, the new quiet preference regression, and the preserved RED/GREEN snapshots. No tests, browser sessions, builds, generation or product edits were run by this reviewer. Performance disposition remains in the separate `performance-review.md`.

## Findings and evidence

No actionable finding in the correction or its new coverage.

`motion-playback.ts:19` reads the initial native preference once. Subsequent enable checks, control state and click handling use the same cached boolean; the existing native change listener updates that boolean from `event.matches` at `:76`–`:84`. Timer/RAF execution therefore no longer reads the getter that the production diagnosis identified as consuming the observed transition before the complete change-handler work occurred.

The transition remains a single coherent path: update preference state, cancel timeout/pending RAF, reset elapsed time, restore the authored transforms, perform the existing eligible restoration draw, and update the disabled reduced-motion utility. Initial reduced motion still prevents scheduling. Clearing the preference resumes only if the user has not paused and the presentation is active. Hidden/offscreen draw guards, abort-scoped listener removal, disposal and authored first-frame initialization are unchanged. No polling, synthetic event dispatch, new scheduler, preference override or production probe was added.

Preserved snapshots directly distinguish the failure from merely stopping animation:

- RED on Home and Atlas: no recorded native change event, enabled **Pause motion** control, transforms different from the first authored pose, but zero draws/RAF requests during the settled reduced window.
- GREEN on both: a trusted `{matches:true}` change event, disabled **Motion off (reduced motion)** control, exact equality with the captured authored transforms, and zero draw/RAF-request deltas over the settled two-second window.

The new test records actual native events and the real renderer's transforms without modifying production behavior or synthesizing a media event. Its quiet post-transition observation avoids `.matches` polling, computed-style access and locator polling that could alter delivery; disabling trace for this separate regression file is justified by the reproduced observation interference. It retains running→pause→resume movement before checking reduced state, so it does not pass merely because animation never began. Test-only response/renderer wrapping means these are correctness observations, not primary performance timing measurements.

Task B reports15/15 covering cases passed, including the two repeated quiet RED→GREEN cases, initial reduced motion, running/paused behavior, focus/context loss, disposal, hidden/offscreen state and observer fallback. Those executions were reviewed as supplied evidence, not independently rerun. Fresh frozen-candidate measurement is still needed to replace the archived failed candidate's overall result.

**Final spec verdict: PASS for this scoped correction.** The preserved evidence and source change resolve the reported stale control/authored-pose failure while retaining the stopped-work contract.

**Final code-quality verdict: PASS.** One event-owned state value removes the inconsistent preference reads without introducing new lifecycle or scheduling complexity. No new breakage identified in the reviewed scope.
