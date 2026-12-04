# Reuse baseline

Written 2026-12-04, before any app code. It records what holoscope takes from earlier projects, under which licence, and what is reimplemented from ideas only.

## Decision

**Reuse baseline: holoscan-core (Apache-2.0) for architecture, infrastructure and Android capture code; every microscope algorithm is written new.** holoscope is a new Apache-2.0 repository. Code is copied only from Apache-2.0 and MIT sources, with attribution in the file header and in [NOTICE](../NOTICE). The GPL-3.0 microscope repositories are studied for ideas and for what they measured; none of their code is copied, translated or paraphrased line by line.

## What comes from holoscan-core (Apache-2.0)

| Piece | How |
|---|---|
| Repository discipline: AGENTS.md contracts, gates fixed before evaluation, twin results never counted, evidence layout, privacy grep, PR flow | adopted |
| C++17 core with a C ABI, no exceptions across it, no dependencies, ctest, a shared library for the Python tools | same structure, new code for microscope algorithms |
| MCAP writer (`mcap_writer.cpp`), CRC32, the frame header and sensor event records | ported with attribution; new profile `holoscope`, new frame schema `holoscope.FrameV1` that adds RAW16 and the per-frame fields a microscope needs (black level, white level, colour gains, lens state, LED state) |
| Vulkan backend: run-time loader (`vk_dynlib.hpp`), function table (`vk_fns.hpp`), device selection, `compile_shaders.py` with committed SPIR-V headers, the lavapipe parity test with a negative control and "a skip is a failure" | ported with attribution, generalised to a small compute runner for several kernels |
| Thread pool with fixed partitioning so results do not depend on the thread count | reimplemented after `parallel.hpp`, same rule |
| Java app without Kotlin or AndroidX, minSdk 21, newer APIs behind `Build.VERSION.SDK_INT`; Gradle/AGP/NDK versions, 16 KB page alignment, no INTERNET permission | adopted |
| Camera2 manual control, held focus with the hold rule, per-frame torch interleave (PR #18), linear tonemap, IMU capture on `CLOCK_BOOTTIME` with the camera's REALTIME timestamps | ported and adapted (single back camera chosen by capability, not by id) |
| Intents plus a JSON report contract, mirrored by a Python twin model of the app for the sim3d digital twin | same pattern, new report `holoscope.report/1` |
| `phone_bench`-style truth benchmarks (PR #19): results tagged `source: phone`, truth uncertainty recorded, the truth never shares a model with the result | same pattern for the microscope gates (`python/holoscope/gates/`) |
| CI: Android build, emulator matrix from API 21, lavapipe, Linux ctest, Python; no macOS or desktop jobs | adopted |

## What comes from other permissive sources

| Source | Licence | Use |
|---|---|---|
| sim3d | Apache-2.0 | The digital twin (`sim3d twin up`): its camera model and USAF, slanted-edge, flat and paper scenes drive holoscope's twin app model. A dependency of the twin tests only, not of the package |
| android-hpc | Apache-2.0 | Idea of a CPU fp64 oracle for every GPU kernel; its Mali-G71 kernels matched the oracle but stored no timings, so nothing is assumed about G71 speed |
| android-3dscan | Apache-2.0 | Nothing needed beyond what holoscan-core already carries |
| sfm-snr-mfsr | MIT | Maths reference for multi-frame super-resolution (MAP with bilateral TV); synthetic results only |

## Ideas reimplemented from GPL-3.0 repositories (no code copied)

| Source | What it showed | What holoscope does with it |
|---|---|---|
| android-microscope | A working Camera2 microscope app (manual focus, GPU live view with peaking, super-resolution, focus stacking, height maps); figures from a Note10; the Note8 probe (`docs/probe/sm-n950f`) and its finding that the bridged camera 2 reports fake characteristics and must never be picked blindly | Same feature list, new code. The probe's static facts are re-verified on the phone before use. Camera choice drops any lens that cannot stream and prefers the camera with the closest calibrated focus, not the highest reported magnification |
| android-instruments | On the Note8: OIS drift about 1 px per 2 s, burst merge N = 8 noise gain 2.83 with OIS off, focus-sweep and timing modes, the camshim facts | OIS off for bursts and stacks; the noise-gain gate G-RAW-3; focus-sweep timing in G-TIME-2 |
| microtopos | Phase-correlation registration, mosaic with a pose graph, ISO 25178 parameters, edge MTF, flat field (desktop USB microscope; stitching 0.21 px RMS on real texture) | Stitching (phase correlation plus global least squares), slanted-edge MTF for G-RES, flat-field correction |
| android-multicam | Camera choice by magnification | Only the idea of ranking cameras by usable object pixel size |
| floss-android-microscope | One Note10 run that crashed after 1263 s; outputs partly fabricated | Nothing, beyond the lesson that every output must be checked against truth |
| parallax | Motion parallax from a moving phone | Not used in the first release |
| microcore zips, UI concept, Gemini transcript (`Anroid_microscop/`) | No licence stated; AI output; its gates are circular, its GPU shaders are never dispatched, µm/px and Z step are hard-coded placeholders | Ideas only, each re-derived and tested here: RAW HDR merge weighted by a noise model, IMU "lucky frame" gating of bursts, kernel-regression super-resolution on Bayer data, focus-curve peak fitting, an A–B profile tool, a replay bundle. The UI concept's layout ideas (mode strip, live readouts, scale bar) inform the app's screen. Eyepiece (afocal) material is not used: this app is the phone alone |

## Facts the plan rests on (to be re-verified on the phone before use)

- Camera 0 of the SM-N950F: 4.30 mm f/1.7, 1.40 µm pixels, 4032 × 3024; closest focus 10 D with CALIBRATED focus distance; FULL with RAW, MANUAL_SENSOR and PER_FRAME_CONTROL; RAW16 and YUV at 30 fps full resolution; static black level 0 (use the capture result's dynamic black level); no lens shading map, no intrinsics.
- At 100 mm a bare phone samples 31 µm per pixel, limited by sampling; the optics allow 46 lp/mm. See [GATES.md](GATES.md).
- The rear LED is driven per frame through Camera2 `FLASH_MODE_TORCH`; mains flicker is 100 Hz, so anti-flicker exposures are multiples of 10 ms.
- IMU at up to 500 Hz on the camera's clock.

## Build order, by value per effort

1. **Core and capture format** with its Python twin, the gate tools (slanted-edge MTF, scale, step height) and CI. Everything else rests on it.
2. **Live view**: manual focus, exposure and ISO, focus peaking, zoom, torch, photo with metadata and a scale estimate; live-rate logging. This alone makes the phone a usable magnifier. Gates G-LIVE, G-TIME-1, G-CRASH.
3. **Calibrated measurement and scale bar**: calibration on a truth length, scale-against-focus calibration, line/polyline/circle/angle tools. Measurement is what turns pictures into microscopy. Gates G-SCALE, G-MEAS.
4. **Focus stack, EDF and height map**: the bare phone's depth of field is 5 mm, so all-in-focus pictures and millimetre-scale heights are the biggest visible gain. Gates G-HEIGHT, G-TIME-2.
5. **RAW burst** with DNG and merge denoise: feeds super-resolution and HDR. Gates G-RAW, G-TIME-4.
6. **Super-resolution**: the only way past the sampling limit. Gates G-RES-2, G-TIME-3.
7. **HDR**. Gates G-HDR, G-TIME-5.
8. **LED modes**: lit/unlit, ambient removal, anti-flicker. Gate G-LED.
9. **Export**: 16-bit and float TIFF, PNG with metadata, PLY/STL height maps. Gate G-EXPORT.
10. **X-Y stitching**. Gate G-STITCH.
11. **Scan library**. Gate G-LIB.

Each is its own pull request with tests and, for a feature, its gate evidence from the phone.
