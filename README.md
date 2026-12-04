# holoscope

A free and open-source Android app that turns a phone into a microscope, using only the phone: its camera, LED, motion sensors and processors. No clip-on lens, stand or other hardware is required.

Status: under construction. Nothing here is released yet.

Phase 1 is a proof of concept tuned and calibrated for one phone, the Samsung SM-N950F (Note8) on LineageOS 20, and its gates are that phone's gates. Phase 2 makes it independent of hardware, vendor, OS and architecture; device-specific code is kept behind a thin per-device profile so that phase 2 is a refactor.

## What to expect from a bare phone

A phone camera focuses no closer than about 10 cm. At that distance a typical main camera (4.3 mm lens, 1.4 µm pixels) sees about 31 µm per pixel, and its aperture limits detail to about 27 µm. A bare phone is therefore a measuring magnifier, not a micrometre microscope. holoscope gets the most out of it with manual focus and exposure, focus stacking and height maps, multi-frame super-resolution, RAW HDR, LED modes, stitching and calibrated measurement. The acceptance gates in [docs/GATES.md](docs/GATES.md) state what is achievable and how each number is checked on a real phone.

A clip-on macro lens multiplies the magnification and works with every mode, but the app never depends on one.

## Design

holoscope follows the architecture of [holoscan-core](https://github.com/Foadsf/holoscan-core): a portable C++17 core with a C ABI, Vulkan compute with a CPU fallback, a Java Camera2 app (minSdk 21, no Kotlin, no AndroidX), a versioned capture format with a Python twin, and gates fixed before the first evaluated run. See [docs/REUSE.md](docs/REUSE.md).

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
