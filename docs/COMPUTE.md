# Compute backends

Which GPU APIs holoscope uses, and why. The decision rule below was written on 2026-12-04, before any measurement it governs; the numbers and the decision are filled in from phone evidence only.

## Today

One GPU path: Vulkan compute, with GLSL compiled to SPIR-V at build time (`core/vulkan/`, `compile_shaders.py`), the loader opened with `dlopen`, every kernel with a CPU twin and a parity test (lavapipe in CI, the Mali-G71 on the test phone). The CPU path is the fallback and the reference.

The RAW burst merge (G-TIME-4) runs its tile search, robustness weights and sample merge on Vulkan (`merge_vk.cpp`, `merge_*.comp`): integer arithmetic with 64-bit helpers on `uvec2` (this Mali has no int64), bit-identical to the CPU merge and to the Python twin (`raw_merge_plan.hpp`, `test_vk_merge`). The grey images and the global search stay on the CPU. Its large buffers stay allocated between merges (`VkBufferArg::slot`) and are written and read in place through the mapping; read-back uses host-cached memory, which on the Mali is not coherent and is invalidated before reading. On the phone the merge of 8 full-size frames takes 1.9-2.0 s in the app, against 5.8-6.2 s for the CPU merge of build 8324622 (`docs/evidence/G-TIME-4/2026-12-05-mali-g71-8265805`).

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

`core/bench/gpubench` (build with `-DHOLOSCOPE_GPUBENCH=ON`) runs the kernels holoscope runs, or stand-ins in their exact shape, on every compute API the device offers, and compares every integer result with its CPU reference: 0 mismatching values required, and `--perturb` (GPU convs without ReLU, GPU SGM with P1 + 5) must make them mismatch. Each time is end to end: host (or camera) buffer in, buffers created and filled, kernels run, result read back to host memory, buffers freed; median of 5 runs after a warm-up, CPU work pinned to the 4 big cores. The OpenCL loader (`dlopen` of the vendor ICD, minimal ABI) and the headless EGL setup are ported from [android-hpc](https://github.com/Foadsf/android-hpc).

| Kernel | Shape |
|---|---|
| conv | the shipping NN arithmetic (`nn_conv.comp`): 4 chained 16→16 3×3 int8/int16 conv layers with ReLU on 1008 × 756 (a quarter-resolution plane stack) |
| merge | hs-capture's robust temporal merge (`python/holoscope/rawmerge.py`): 8 RAW16 frames of the full 4032 × 3024 mosaic onto frame 0, σ from the noise model at the reference, weight 1 up to z = 3 falling to 0 at z = 5; fixed point (σ in 1/16 DN from an exact integer square root). Alignment is not included |
| sgm | hs-topo's plane-sweep SGM (`core/src/topo_mv/sgm.cpp`): census 5 × 5 of three views, mean Hamming × 8 cost over two sources per depth label, 8 aggregation paths (P1 10, P2 120, uint16 sums), winner-take-all; a Q16 affine map per label and source stands in for the rolling-shutter projection in double precision. D = 64 at 1008 × 756; D = 512 at 336 × 252 and 504 × 378 |
| focus | live-view focus measure: modified Laplacian of the luma summed over 16 × 16 tiles of a 1440 × 1080 RGBA8 frame held in an `AHardwareBuffer` (the camera's buffer type); read through a CPU copy, or in place where the API can import it |

### Results on the Mali-G71 (SM-N950F, Android 13; 2026-12-04)

Evidence: `docs/evidence/COMPUTE/2026-12-04-mali-g71-vulkan-opencl/` (Vulkan and OpenCL in one session) and `docs/evidence/COMPUTE/2026-12-04-mali-g71-vulkan-gles/` (Vulkan and OpenGL ES in one session).

Vulkan vs OpenGL ES 3.1, one session (phone did not cool below 45 °C in 30 min of waiting; CPU zones 64–65 °C at the start and 73–76 °C at the end; big cores at 1703 MHz of a 2314 MHz cap throughout; little-core cap 1690 MHz, little cores 1690 → 1456 MHz; GPU clock 260 MHz at the end, idle-reading 0 at the start; `freq_start.txt`, `freq_end.txt`):

| Kernel | Vulkan e2e | GLES e2e | GLES ÷ Vulkan speed | exact |
|---|---|---|---|---|
| conv, int | 284 ms | 255 ms | 1.11 × | both |
| merge | 148 ms | 150 ms | 0.98 × | both |
| sgm D64 1008 × 756 | 638 ms | 652 ms | 0.98 × | both |
| sgm D512 336 × 252 | 958 ms | 990 ms | 0.97 × | both |
| sgm D512 504 × 378 | 2133 ms | 2126 ms | 1.00 × | both |
| focus, copy from the camera buffer | 7.95 ms | 8.87 ms | 0.90 × | both |
| focus, camera buffer in place (`EGLImage` as `GL_TEXTURE_2D`) | Vulkan 1.0.97 here cannot import it | 3.09 ms | **2.58 ×** | yes |
| focus, camera buffer in place (`GL_TEXTURE_EXTERNAL_OES`) | | 2.66 ms | **2.99 ×** | yes on this RGBA buffer; a camera's YUV external texture is converted by the driver, so preview only |

The focus kernel itself takes about 2 ms on either API (Vulkan 2.42 ms, GLES 2.06 ms); the gain is the copy out of the camera buffer that GLES avoids.

Vulkan vs OpenCL, one session (CPU zones 60 → 69 °C during the run; frequencies were not yet recorded in this session):

| Kernel | Vulkan e2e | OpenCL e2e | OpenCL ÷ Vulkan speed | exact |
|---|---|---|---|---|
| conv, int | 270 ms | 575 ms | 0.47 × | both |
| conv, int, buffers kept between calls | (not offered by VkCompute) | 564 ms | 0.48 × | yes |
| conv, fp16 (preview only) | no fp16 arithmetic on this Vulkan driver | 108 ms | 2.5 × vs Vulkan int | max error 45 int16 units of 32767 |
| merge | 129 ms | 108 ms | 1.19 × | both |
| sgm D64 1008 × 756 | 648 ms | 949 ms | 0.68 × | both |
| sgm D512 336 × 252 | 992 ms | 1511 ms | 0.66 × | both |
| sgm D512 504 × 378 | 2154 ms | 3159 ms | 0.68 × | both |
| focus, copy from the camera buffer | 6.8 ms | 9.2 ms | 0.73 × | both |
| focus, camera buffer imported | Vulkan 1.0.97 here has no AHardwareBuffer import | not possible: no `cl_arm_import_memory_android_hardware_buffer`; importing the buffer's CPU mapping (`cl_arm_import_memory_host`) fails with -6 | | |

The single-threaded CPU references take 0.94 s (merge), 6.4 s (sgm D64) and 10.2 s (sgm D512 504 × 378); the 4-thread NEON conv takes 562 ms.

Negative control: with `--perturb` the same binaries report 7 (OpenCL session) and 6 (GLES session) integer results differing from the CPU reference, as required (`gpubench_perturb.txt` in each directory), so the 0-mismatch results above are not a comparison that cannot fail.

Findings outside the timings:

- OpenCL on this phone loads (`libOpenCL.so` through `dlopen`, OpenCL 2.0) and is exact for every integer kernel; its extensions offer fp16, int8 dot products and host/dma-buf import, but not AHardwareBuffer import.
- OpenGL ES 3.1 compute runs the same GLSL as Vulkan; the Mali compiler crashes (SIGSEGV inside `libGLES_mali.so`) on a compute shader that calls `texelFetch` on a `samplerExternalOES`; `texture()` with nearest filtering is used instead.
- The SGM stand-in's affine map per label is for timing only. hs-topo's geometry (z ≈ 100 mm, baselines up to 26 mm, a ~21 mm field) makes each label's map a plane-induced homography whose projective term moves pixels by about 0.5–1 px at the image edges, so a GPU port for measurement would use a Q16 homography with a per-pixel integer divide, or a per-tile (e.g. 32 × 32) affine fitted at the tile corners; both stay bit-exact, and their extra cost is small next to the census gather and the aggregation.
- The SGM volume at D = 512 is 3 bytes per label and pixel here (uint8 cost, uint16 sums): 1.17 GB at 1008 × 756, beyond one GPU buffer and most of the app's memory. Full-resolution D = 512 needs tiling or coarse-to-fine (`depth_coarse_to_fine` in hs-topo's `dense.hpp`).

## Decision

Measured against the rule above on the Mali-G71:

- **Vulkan stays** the one portable GPU backend: it is exact everywhere, and on the heavy kernels (conv, merge, SGM at D 64 and 512) no other API is more than 1.19 × faster (OpenCL merge; GLES conv 1.11 ×).
- **OpenCL is not added.** No kernel reaches 1.5 × (best: merge, 1.19 ×; conv and SGM are slower), and it cannot import the camera buffer on this phone. Its fp16 conv (108 ms, 2.5 ×) is preview-grade only (max error 45 of 32767) and the learned models are not a preview path, so it is not added either.
- **OpenGL ES qualifies for one kernel: the live-view focus measure reading the camera buffer in place** (2.6 × with `GL_TEXTURE_2D`, 3.0 × with the external target, both including the import). It is the only path that avoids the copy, because this phone's Vulkan 1.0.97 lacks `VK_ANDROID_external_memory_android_hardware_buffer`; on a phone that has it, Vulkan import would be measured against it first. Per rule 3 it enters behind the same C API as the CPU and Vulkan focus kernels with a CPU parity test, and as a preview quantity only: the camera's YUV external texture is converted by the driver, which is not bit-exact across devices, so any focus number reported as a measurement (focus search, depth from focus) keeps using the CPU or Vulkan path on the copied planes. The app's live view already draws peaking with a GLES fragment shader on the camera's `SurfaceTexture`, so the kernel belongs in that context. It is not implemented yet: the benchmark kernel in `core/bench` is the measured candidate, not the product path. The other live-view kernels named under Candidates (peaking, shake) were not benchmarked and are not covered by this decision.
- Nothing else is added. The gpubench tool stays in `core/bench` (off by default) to repeat the measurement on other phones.

Segfault seen while building the benchmark: the Mali GLES compiler (`libGLES_mali.so`, r16p0) crashes with SIGSEGV while compiling a compute shader that calls `texelFetch` on a `samplerExternalOES`; located by stage tracing and the crash log buffer (`gles_compile_crash.txt`). Sampling with `texture()` and nearest filtering compiles and is exact; the benchmark uses it.
