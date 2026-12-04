# Compute backends

Which GPU APIs holoscope uses, and why. The decision rule below was written on 2026-12-04, before any measurement it governs; the numbers and the decision are filled in from phone evidence only.

## Today

One GPU path: Vulkan compute, with GLSL compiled to SPIR-V at build time (`core/vulkan/`, `compile_shaders.py`), the loader opened with `dlopen`, every kernel with a CPU twin and a parity test (lavapipe in CI, the Mali-G71 on the test phone). The CPU path is the fallback and the reference.

## Candidates

- **OpenCL** (Mali-G71: OpenCL 2.0, vendor ICD opened with `dlopen`; Android 12+ needs `<uses-native-library android:name="libOpenCL.so" android:required="false"/>`). Not part of the NDK and not on every phone, so it could only ever be an optional accelerator.
- **OpenGL ES 3.1 compute**, for live-view kernels (peaking, focus measure, shake) that could sample the camera's external texture directly and avoid a copy.
- **SYCL**: no real implementation is packaged for Android, so it is not a candidate.
- **NNAPI**: on this phone it is the CPU reference implementation only, so it is not a candidate for the learned models.

## Decision rule (fixed before measuring)

1. Vulkan/SPIR-V stays the one portable GPU backend.
2. OpenCL or GLES is added **only for a kernel** where the measured end-to-end gain on the phone, **including transfers** (host buffer or camera buffer in, result in host memory or on screen), is **at least 1.5×** over the Vulkan path for that kernel, median of at least 5 runs after a warm-up, both paths run in one session under the phone lock.
3. Any added path sits behind the same C API as the Vulkan and CPU paths and has a CPU parity test. Measurement paths stay bit-identical to the CPU reference (G-DET-1), so they use integer or fixed-point arithmetic. fp16 is allowed only for preview or display, never for a number that is reported as a measurement.
4. If no kernel reaches 1.5×, the numbers are recorded here and nothing is added.

## Benchmark

To be filled in from the phone run: kernels, sizes, numbers, decision.
