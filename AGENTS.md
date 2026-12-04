# Agent guide

Rules for AI agents (and humans) changing this repository. The architecture and discipline follow [holoscan-core](https://github.com/Foadsf/holoscan-core).

## What this is

An Android app that turns the phone alone into a microscope: its own cameras, LED, IMU and compute. It must run on Android phones generally (minSdk 21), degrade gracefully by capability, and never depend on a specific vendor, a clip-on lens or any other attachment. The SM-N950F is the test phone, not the only target.

## Contracts that must not drift

- **Capture format** ([docs/FORMAT.md](docs/FORMAT.md)): the C++ writer in `core/`, the Python writer/reader in `python/holoscope/` and the app must agree byte for byte; the parity test checks it. Never move an existing field; add fields in reserved bytes or a new schema version.
- **App intents and report** (`holoscope.report/1`): the app (`android/app/src/main/java/io/github/foadsf/holoscope/`) and its twin model (`python/holoscope/twin_app.py`) take the same extras, write the same file names and report fields, and use the same default parameters. Change both in the same commit.
- **Gates** ([docs/GATES.md](docs/GATES.md)): fixed before the first evaluated run. Never relax one to make a result pass; fix the cause or report the failure. A gate passes only on a real phone with its evidence committed under `docs/evidence/`.
- **Determinism**: every core result is independent of the thread count (fixed tiling, fixed reduction order). Tests check it.

## Testing against the twin

- Start the twin with `sim3d twin up`, then target it explicitly: `adb -s 127.0.0.1:5600`. A physical phone may be attached at the same time; always pass `-s`.
- `adb shell getprop ro.sim3d.twin` prints `1` only on the twin.
- Twin results go to `results-twin/` and carry a `sim3d_twin` key. Never present a twin result as a phone measurement.

## Phone safety

- Install with `adb install -r` only; never uninstall another app, never touch the user's own photo or scan folders.
- Never commit device serials, IMEIs, MAC addresses, account data or personal paths. Before every commit, grep the staged diff for them.

## Checks before committing

```sh
cmake -S core -B build/core -DHOLOSCOPE_VULKAN=OFF && cmake --build build/core --config Release && ctest --test-dir build/core -C Release --output-on-failure
ruff check --select F,E9 python
python -m pytest -q python/tests -m "not twin"
cd android && ./gradlew assembleDebug testDebugUnitTest      # when android/ changed
```

For the Vulkan backend, run the parity tests on a real or software driver (`vulkan.yml` does it on lavapipe). A skipped parity test counts as a failure.

## Style

- C++17, no exceptions across the C ABI, no third-party dependencies in `core/`.
- Java for the app (no Kotlin, no AndroidX); keep minSdk 21 working: guard newer APIs with `Build.VERSION.SDK_INT` (Java) or `__builtin_available` (NDK).
- Python ≥ 3.10, numpy only in the package (scipy/OpenCV allowed in tools and tests); type hints where practical; line length 120.
- Docs: one paragraph per line in Markdown. SI units; keys that are not SI name their unit (`_um`, `_mm`, `_ms`).
- CI is Android-only plus the host tests that support it: assembleDebug, emulator tests, lavapipe, Linux core ctest, Python. No macOS or desktop app jobs.
