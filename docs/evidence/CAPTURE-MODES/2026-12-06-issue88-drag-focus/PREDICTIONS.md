# Predictions for issue #88 (a focus drag on the preview does not count as focus set by hand), written before any phone reading

Sequence on the test phone, the same for both builds (main at the branch base, then the fix): force-stop and launch the app, select Stack, drag up on the preview (a vertical swipe, which sets the focus by hand), then press the shutter. The bench scene is the dark, low-texture one in which the focus searches of 2026-12-06 found no peak.

1. main: the drag does not set `focusByHand`, so the shutter runs the pre-shot search first; it finds no peak and refuses the shot ("no focus peak"). No stack report is written within 90 s.
2. fix: the shutter keeps the dragged focus, and a stack run writes its report within 90 s, with no `focus_search` object (no search ran before it) and a `stack_centre_d` parameter equal to the dragged focus.
3. If main's search does find a peak (the scene differs), main writes a stack report that carries a `focus_search` object; the fix's report carries none. That difference is then the test.
