# Predictions for issue #86 (the shutter stays busy after an interrupted focus search), written before any phone reading

Sequences on the test phone, the same for both builds (main at the branch base, then the fix). The app is force-stopped first, so no focus was set by hand and the shutter searches before it shoots.

Case B, Surface: select Surface and press the shutter (the focus search starts), press Home about 1 s later, come back after 5 s, then press the shutter again.

1. main: the interrupted search's callback is dropped, the "surface" run never ends, and no `report_<run>.json` is written for it. The second press is refused as busy, so no new run starts either: no new surface report within 60 s.
2. fix: the interrupted run ends `failed` with the warning "camera closed during the focus search", and the second press starts a new surface run, which writes its own report.

Case A, Stack: select Stack and press the shutter (the pre-shot search starts), tap the preview about 0.5 s later, wait for the tap's search, then press the shutter again.

3. main: the tap's search takes over the pre-shot search's callback, `preShotSearch` stays true, no stack run starts from either press, and no new stack report is written within 60 s.
4. fix: the tap is refused as busy, the pre-shot search finishes and its stack run writes a report, and the second press starts a second stack run.

If a step lands outside its window (the search finished before Home or the tap), that case is reported as not showing the bug, not tuned.
