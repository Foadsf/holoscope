# Gallery: user captures by default, test captures behind a toggle. Prediction (written 2026-12-05, before the run)

**The rules** (from the orchestrator's brief; the field is #68's `Report.source`):

- A gallery file (`photo_*` or `stitch_*`, `.png` or `.jpg`) is the user's when its image metadata says `"source": "user"`.
- Otherwise, when its run's report says so.
- With no field in either, when its name is the shutter's: `(photo|stitch)_YYYYMMDD-HHMMSS(_suffix)?.(png|jpg)`.
- Previews and derived images follow their parent run by name.
- Nothing is deleted.

**The expected split** is computed in the run, before the new build is read, by `gallery_expect.py`. It implements the rules again in Python, not the app's Java, from the phone's own folder: its file list, every `report_*.json`, and the first 256 KB of every capture PNG, where the metadata chunk sits before the image data.

**The run** (one lock hold, the real UI with uiautomator taps only):

1. The installed build's gallery count (that build lists `photo_*` only).
2. The expected split.
3. The new build's gallery: default view, then the toggle.
4. One photo from the shutter in Photo mode (a user capture) and one by intent (`phone.py photo gal_auto`, automated).
5. The gallery again, default view and toggled.

**Predictions:**

1. **Before:** the installed build's count equals the number of `photo_*.png/.jpg` files in the folder.
2. **New build, default view:** "Captures · U" with U = expected user, and the toggle reads "Show test captures (T)" with T = expected test.
3. **New build, toggled:** "Captures · U + T", which is the expected total (`photo_*` and `stitch_*`).
4. **After the two photos:**
   - the default view shows U + 1, and its first thumbnail is the shutter photo's PNG;
   - the toggle reads T + 1;
   - toggled, the view shows U + T + 2.
   - The user photo's report has `"source": "user"` and the intent's has `"automated"`.
5. **Nothing deleted:** the toggled count after is the toggled count before + 2.

Any mismatch is reported with both numbers, and the file names in question are compared with `expected_before.json`.
