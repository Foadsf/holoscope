// SPDX-License-Identifier: Apache-2.0
// JNI bridge: the Java app reaches the C++ core only through its C ABI (c_api.h), plus EGL frame timestamps for the
// live-view latency measurement and the Vulkan selftest. No C++ exception crosses into Java.
#include <jni.h>

#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <android/log.h>

#include <cstring>
#include <string>
#include <vector>

#include "holoscope/c_api.h"
#include "holoscope/focus.hpp"

#if defined(HOLOSCOPE_HAS_VK)
#include "vk_compute.hpp"
#include "vk_kernels.hpp"
#endif

#define TAG "holoscope"
#define LOGW(...) __android_log_print(ANDROID_LOG_WARN, TAG, __VA_ARGS__)

namespace {

std::string str(JNIEnv* env, jstring s) {
    if (!s) return {};
    const char* c = env->GetStringUTFChars(s, nullptr);
    std::string out = c ? c : "";
    if (c) env->ReleaseStringUTFChars(s, c);
    return out;
}

// Runs f, mapping any C++ exception (bad_alloc from a string or vector) to fail: none may cross into Java.
template <class R, class F>
R guard(R fail, F&& f) noexcept {
    try {
        return f();
    } catch (...) {
        return fail;
    }
}

// A direct buffer holding h rows of w bytes, stride bytes apart; null when it does not.
const uint8_t* plane(JNIEnv* env, jobject buf, int w, int h, int stride) {
    if (!buf || w <= 0 || h <= 0 || stride < w) return nullptr;
    auto* p = static_cast<const uint8_t*>(env->GetDirectBufferAddress(buf));
    const jlong cap = env->GetDirectBufferCapacity(buf);
    if (!p || cap < 0 || static_cast<uint64_t>(cap) < static_cast<uint64_t>(stride) * (h - 1) + w) return nullptr;
    return p;
}

// Bytes of an NV21 frame of w x h (luma, then VU rows of 2*ceil(w/2) bytes at half height); w, h > 0.
uint64_t nv21_bytes(int w, int h) {
    return static_cast<uint64_t>(w) * h + 2 * static_cast<uint64_t>((w + 1) / 2) * ((h + 1) / 2);
}

bool holds(JNIEnv* env, jarray a, uint64_t n) { return !a || static_cast<uint64_t>(env->GetArrayLength(a)) >= n; }

// EGL_ANDROID_get_frame_timestamps (API 26+ drivers), resolved at run time.
#ifndef EGL_TIMESTAMPS_ANDROID
#define EGL_TIMESTAMPS_ANDROID 0x3430
#define EGL_DISPLAY_PRESENT_TIME_ANDROID 0x343A
#define EGL_TIMESTAMP_PENDING_ANDROID ((EGLnsecsANDROID)-2)
#define EGL_TIMESTAMP_INVALID_ANDROID ((EGLnsecsANDROID)-1)
typedef khronos_stime_nanoseconds_t EGLnsecsANDROID;
#endif
typedef EGLBoolean (*PFN_tsSupported)(EGLDisplay, EGLSurface, EGLint);
typedef EGLBoolean (*PFN_getNextFrameId)(EGLDisplay, EGLSurface, EGLuint64KHR*);
typedef EGLBoolean (*PFN_getFrameTimestamps)(EGLDisplay, EGLSurface, EGLuint64KHR, EGLint, const EGLint*,
                                             EGLnsecsANDROID*);
PFN_getNextFrameId g_next_id = nullptr;
PFN_tsSupported g_ts_supported = nullptr;
// EGL_REQUESTED_PRESENT_TIME .. EGL_READS_DONE_TIME (0x3434..0x343C), in this order.
const EGLint kTsNames[9] = {0x3434, 0x3435, 0x3436, 0x3437, 0x3438, 0x3439, 0x343A, 0x343B, 0x343C};
PFN_getFrameTimestamps g_frame_ts = nullptr;

}  // namespace

extern "C" {

JNIEXPORT jint JNICALL Java_io_github_foadsf_holoscope_Native_abiVersion(JNIEnv*, jclass) {
    return hsp_abi_version();
}

JNIEXPORT void JNICALL Java_io_github_foadsf_holoscope_Native_setThreads(JNIEnv*, jclass, jint n) {
    hsp_set_threads(n);
}

JNIEXPORT jlong JNICALL Java_io_github_foadsf_holoscope_Native_captureOpen(JNIEnv* env, jclass, jstring path,
                                                                            jstring library, jstring device,
                                                                            jstring session, jlong create_ns,
                                                                            jstring run_id) {
    return guard<jlong>(0, [&] {
        return reinterpret_cast<jlong>(hsp_capture_open(str(env, path).c_str(), str(env, library).c_str(),
                                                        str(env, device).c_str(), str(env, session).c_str(),
                                                        static_cast<uint64_t>(create_ns), str(env, run_id).c_str()));
    });
}

JNIEXPORT jint JNICALL Java_io_github_foadsf_holoscope_Native_captureWriteFrame(JNIEnv* env, jclass, jlong h,
                                                                                 jstring camera_id, jbyteArray header,
                                                                                 jbyteArray pixels, jlong publish_ns) {
    if (!h || !header || env->GetArrayLength(header) < 128) return HSP_ERR_ARG;
    uint8_t hb[128];
    env->GetByteArrayRegion(header, 0, 128, reinterpret_cast<jbyte*>(hb));
    // the core copies payload_bytes (u32 LE @116, docs/FORMAT.md) from pixels: the array must hold them
    const uint32_t payload = static_cast<uint32_t>(hb[116]) | static_cast<uint32_t>(hb[117]) << 8 |
                             static_cast<uint32_t>(hb[118]) << 16 | static_cast<uint32_t>(hb[119]) << 24;
    if (payload && (!pixels || static_cast<uint64_t>(env->GetArrayLength(pixels)) < payload)) return HSP_ERR_ARG;
    return guard<jint>(HSP_ERR_INTERNAL, [&] {
        const std::string cam = str(env, camera_id);
        jbyte* pb = pixels ? env->GetByteArrayElements(pixels, nullptr) : nullptr;
        if (pixels && !pb) return static_cast<jint>(HSP_ERR_INTERNAL);
        const int rc = hsp_capture_write_frame(reinterpret_cast<void*>(h), cam.c_str(), hb,
                                               reinterpret_cast<const uint8_t*>(pb), static_cast<uint64_t>(publish_ns));
        if (pb) env->ReleaseByteArrayElements(pixels, pb, JNI_ABORT);
        return static_cast<jint>(rc);
    });
}

JNIEXPORT jint JNICALL Java_io_github_foadsf_holoscope_Native_captureWriteSensor(JNIEnv* env, jclass, jlong h,
                                                                                  jbyteArray ev, jlong publish_ns) {
    if (!h || !ev || env->GetArrayLength(ev) < 40) return HSP_ERR_ARG;
    uint8_t b[40];
    env->GetByteArrayRegion(ev, 0, 40, reinterpret_cast<jbyte*>(b));
    return hsp_capture_write_sensor(reinterpret_cast<void*>(h), b, static_cast<uint64_t>(publish_ns));
}

JNIEXPORT jint JNICALL Java_io_github_foadsf_holoscope_Native_captureClose(JNIEnv* env, jclass, jlong h,
                                                                            jstring stats, jlong ns) {
    if (!h) return HSP_ERR_ARG;
    return guard<jint>(HSP_ERR_INTERNAL, [&] {
        return static_cast<jint>(
            hsp_capture_close(reinterpret_cast<void*>(h), str(env, stats).c_str(), static_cast<uint64_t>(ns)));
    });
}

// NV21 frame -> RGB PNG with scale and text chunks. kv holds key, value, key, value...
JNIEXPORT jint JNICALL Java_io_github_foadsf_holoscope_Native_writePngNv21(JNIEnv* env, jclass, jstring path,
                                                                            jbyteArray nv21, jint w, jint h,
                                                                            jdouble ppm, jobjectArray kv, jint level) {
    if (!nv21 || w <= 0 || h <= 0) return HSP_ERR_ARG;
    if (!holds(env, nv21, nv21_bytes(w, h))) return HSP_ERR_ARG;
    return guard<jint>(HSP_ERR_INTERNAL, [&]() -> jint {
        std::string text;
        const jsize n = kv ? env->GetArrayLength(kv) : 0;
        for (jsize i = 0; i + 1 < n; i += 2) {
            auto k = static_cast<jstring>(env->GetObjectArrayElement(kv, i));
            auto v = static_cast<jstring>(env->GetObjectArrayElement(kv, i + 1));
            const std::string ks = str(env, k), vs = str(env, v);
            env->DeleteLocalRef(k);
            env->DeleteLocalRef(v);
            text += ks;
            text.push_back('\0');
            text += vs;
            text.push_back('\0');
        }
        text.push_back('\0');
        std::vector<uint8_t> rgb(static_cast<size_t>(w) * h * 3);
        jbyte* b = env->GetByteArrayElements(nv21, nullptr);
        if (!b) return HSP_ERR_INTERNAL;
        const auto* y = reinterpret_cast<const uint8_t*>(b);
        int rc = hsp_nv21_to_rgb(y, w, y + static_cast<size_t>(w) * h, 2 * ((w + 1) / 2), w, h, rgb.data());
        env->ReleaseByteArrayElements(nv21, b, JNI_ABORT);
        if (rc != HSP_OK) return rc;
        return hsp_write_png(str(env, path).c_str(), rgb.data(), w, h, 3, 8, ppm, text.c_str(), level);
    });
}

JNIEXPORT jint JNICALL Java_io_github_foadsf_holoscope_Native_pngCompressed(JNIEnv*, jclass) {
    return hsp_png_compressed();
}

// Object-plane mapping (core measure.hpp): params as hsp_plane_map, xy interleaved; returns plane mm (NaN = miss).
JNIEXPORT jdoubleArray JNICALL Java_io_github_foadsf_holoscope_Native_planeMap(JNIEnv* env, jclass, jdoubleArray params,
                                                                              jdoubleArray xy) {
    if (!params || !xy || env->GetArrayLength(params) < 10) return nullptr;
    const jsize n2 = env->GetArrayLength(xy);
    return guard<jdoubleArray>(nullptr, [&]() -> jdoubleArray {
        std::vector<double> p(10), in(n2), out(n2);
        env->GetDoubleArrayRegion(params, 0, 10, p.data());
        env->GetDoubleArrayRegion(xy, 0, n2, in.data());
        if (hsp_plane_map(p.data(), n2 / 2, in.data(), out.data()) != HSP_OK) return nullptr;
        jdoubleArray r = env->NewDoubleArray(n2);
        if (r) env->SetDoubleArrayRegion(r, 0, n2, out.data());
        return r;
    });
}

// ---- depth from focus (DepthFromFocus.java): the core's streaming hsp_dff_* API, any image size.
JNIEXPORT jlong JNICALL Java_io_github_foadsf_holoscope_Native_dffCreate(JNIEnv*, jclass, jint w, jint h, jint stride,
                                                                       jint window_r, jint aif_r, jint fit_half,
                                                                       jdouble threshold, jdouble rel_noise,
                                                                       jdouble min_ratio, jdouble min_z) {
    return reinterpret_cast<jlong>(
        hsp_dff_create(w, h, stride, window_r, aif_r, fit_half, threshold, rel_noise, min_ratio, min_z));
}

JNIEXPORT jint JNICALL Java_io_github_foadsf_holoscope_Native_dffAddSlice(JNIEnv* env, jclass, jlong h, jbyteArray y,
                                                                        jint y_stride, jdouble focus_d, jdouble scale,
                                                                        jdouble tx, jdouble ty) {
    int iw = 0, ih = 0;
    if (!h || !y || hsp_dff_image_size(reinterpret_cast<void*>(h), &iw, &ih) != HSP_OK) return -1;
    // the core reads ih rows of iw bytes, y_stride apart
    if (y_stride < iw || !holds(env, y, static_cast<uint64_t>(y_stride) * (ih - 1) + iw)) return -1;
    void* p = env->GetPrimitiveArrayCritical(y, nullptr);
    if (!p) return -1;
    int rc = hsp_dff_add_slice(reinterpret_cast<void*>(h), static_cast<const uint8_t*>(p), y_stride, focus_d, scale,
                               tx, ty);
    env->ReleasePrimitiveArrayCritical(y, p, JNI_ABORT);
    return rc;
}

// An NV21 slice (luma w x height, then interleaved VU at half resolution, rows of 2*ceil(w/2) bytes).
JNIEXPORT jint JNICALL Java_io_github_foadsf_holoscope_Native_dffAddSliceNv21(JNIEnv* env, jclass, jlong h,
                                                                            jbyteArray nv21, jint w, jint height,
                                                                            jdouble focus_d, jdouble scale,
                                                                            jdouble tx, jdouble ty) {
    int iw = 0, ih = 0;
    if (!h || !nv21 || hsp_dff_image_size(reinterpret_cast<void*>(h), &iw, &ih) != HSP_OK) return -1;
    // the core reads the handle's size, whatever w and height say: they must agree, and the array hold it
    if (w != iw || height != ih || !holds(env, nv21, nv21_bytes(w, height))) return -1;
    void* p = env->GetPrimitiveArrayCritical(nv21, nullptr);
    if (!p) return -1;
    const auto* y = static_cast<const uint8_t*>(p);
    int rc = hsp_dff_add_slice_vu(reinterpret_cast<void*>(h), y, w, y + static_cast<size_t>(w) * height,
                                  2 * ((w + 1) / 2), focus_d, scale, tx, ty);
    env->ReleasePrimitiveArrayCritical(nv21, p, JNI_ABORT);
    return rc;
}

JNIEXPORT jintArray JNICALL Java_io_github_foadsf_holoscope_Native_dffGridSize(JNIEnv* env, jclass, jlong h) {
    int gw = 0, gh = 0;
    if (!h || hsp_dff_grid_size(reinterpret_cast<void*>(h), &gw, &gh) != HSP_OK) return nullptr;
    jint v[2] = {gw, gh};
    jintArray r = env->NewIntArray(2);
    if (r) env->SetIntArrayRegion(r, 0, 2, v);
    return r;
}

// Any output array may be null; noise (length >= 1) receives the noise floor.
JNIEXPORT jint JNICALL Java_io_github_foadsf_holoscope_Native_dffFinish(JNIEnv* env, jclass, jlong h,
                                                                       jfloatArray depth_d, jfloatArray sigma_d,
                                                                       jfloatArray peak, jbyteArray flags,
                                                                       jbyteArray aif, jbyteArray aif_vu,
                                                                       jbyteArray index, jdoubleArray noise) {
    int gw = 0, gh = 0, iw = 0, ih = 0;
    void* hd = reinterpret_cast<void*>(h);
    if (!h || hsp_dff_grid_size(hd, &gw, &gh) != HSP_OK || hsp_dff_image_size(hd, &iw, &ih) != HSP_OK) return -1;
    // the core fills every non-null output whole: grid outputs gw*gh, images iw*ih, chroma nv21_bytes - iw*ih
    const uint64_t cells = static_cast<uint64_t>(gw) * gh, px = static_cast<uint64_t>(iw) * ih;
    if (!holds(env, depth_d, cells) || !holds(env, sigma_d, cells) || !holds(env, peak, cells) ||
        !holds(env, flags, cells) || !holds(env, aif, px) || !holds(env, index, px) ||
        !holds(env, aif_vu, nv21_bytes(iw, ih) - px))
        return -1;
    auto f = [&](jfloatArray a) { return a ? env->GetFloatArrayElements(a, nullptr) : nullptr; };
    auto b = [&](jbyteArray a) { return a ? env->GetByteArrayElements(a, nullptr) : nullptr; };
    jfloat *d = f(depth_d), *s = f(sigma_d), *pk = f(peak);
    jbyte *fl = b(flags), *ai = b(aif), *av = b(aif_vu), *ix = b(index);
    double nf = 0;
    const bool got = (!depth_d || d) && (!sigma_d || s) && (!peak || pk) && (!flags || fl) && (!aif || ai) &&
                     (!aif_vu || av) && (!index || ix);
    int rc = got ? hsp_dff_finish_vu(hd, d, s, pk, reinterpret_cast<uint8_t*>(fl), reinterpret_cast<uint8_t*>(ai),
                                     reinterpret_cast<uint8_t*>(av), reinterpret_cast<uint8_t*>(ix), &nf)
                 : -1;
    if (av) env->ReleaseByteArrayElements(aif_vu, av, 0);
    if (d) env->ReleaseFloatArrayElements(depth_d, d, 0);
    if (s) env->ReleaseFloatArrayElements(sigma_d, s, 0);
    if (pk) env->ReleaseFloatArrayElements(peak, pk, 0);
    if (fl) env->ReleaseByteArrayElements(flags, fl, 0);
    if (ai) env->ReleaseByteArrayElements(aif, ai, 0);
    if (ix) env->ReleaseByteArrayElements(index, ix, 0);
    if (noise && env->GetArrayLength(noise) >= 1) env->SetDoubleArrayRegion(noise, 0, 1, &nf);
    return rc;
}

JNIEXPORT void JNICALL Java_io_github_foadsf_holoscope_Native_dffFree(JNIEnv*, jclass, jlong h) {
    if (h) hsp_dff_free(reinterpret_cast<void*>(h));
}

// Gravity direction in the camera frame from an accelerometer reading; null for a zero reading.
JNIEXPORT jdoubleArray JNICALL Java_io_github_foadsf_holoscope_Native_cameraDown(JNIEnv* env, jclass, jint orientation,
                                                                                jboolean back, jdoubleArray accel) {
    if (!accel || env->GetArrayLength(accel) < 3) return nullptr;
    double a[3], d[3];
    env->GetDoubleArrayRegion(accel, 0, 3, a);
    if (hsp_camera_down(orientation, back ? 1 : 0, a, d) != HSP_OK) return nullptr;
    jdoubleArray r = env->NewDoubleArray(3);
    if (r) env->SetDoubleArrayRegion(r, 0, 3, d);
    return r;
}

// Mean modified Laplacian of a luma plane (direct ByteBuffer, pixel stride 1) over a rectangle.
JNIEXPORT jdouble JNICALL Java_io_github_foadsf_holoscope_Native_focusScore(JNIEnv* env, jclass, jobject buf,
                                                                             jint w, jint h, jint stride, jint x0,
                                                                             jint y0, jint x1, jint y1) {
    const uint8_t* p = plane(env, buf, w, h, stride);
    if (!p) return -1.0;
    return hsp_focus_score(p, w, h, stride, x0, y0, x1, y1);
}

// Mean and fraction of clipped (>= 250) pixels of a luma plane, subsampled by 4: [mean, clipped].
JNIEXPORT jdoubleArray JNICALL Java_io_github_foadsf_holoscope_Native_lumaStats(JNIEnv* env, jclass, jobject buf,
                                                                                 jint w, jint h, jint stride) {
    const uint8_t* p = plane(env, buf, w, h, stride);
    jdouble out[2] = {-1, -1};
    if (p) {
        long long s = 0, clip = 0, n = 0;
        for (int y = 0; y < h; y += 4)
            for (int x = 0; x < w; x += 4) {
                const int v = p[static_cast<size_t>(y) * stride + x];
                s += v;
                clip += v >= 250;
                ++n;
            }
        if (n) {
            out[0] = static_cast<double>(s) / n;
            out[1] = static_cast<double>(clip) / n;
        }
    }
    jdoubleArray a = env->NewDoubleArray(2);
    if (a) env->SetDoubleArrayRegion(a, 0, 2, out);
    return a;
}

// Enables EGL frame timestamps on the current surface; false when the driver lacks the extension.
JNIEXPORT jboolean JNICALL Java_io_github_foadsf_holoscope_Native_eglEnableTimestamps(JNIEnv*, jclass) {
    EGLDisplay d = eglGetCurrentDisplay();
    EGLSurface s = eglGetCurrentSurface(EGL_DRAW);
    if (d == EGL_NO_DISPLAY || s == EGL_NO_SURFACE) return JNI_FALSE;
    const char* ext = eglQueryString(d, EGL_EXTENSIONS);
    if (!ext || !std::strstr(ext, "EGL_ANDROID_get_frame_timestamps")) return JNI_FALSE;
    g_next_id = reinterpret_cast<PFN_getNextFrameId>(eglGetProcAddress("eglGetNextFrameIdANDROID"));
    g_frame_ts = reinterpret_cast<PFN_getFrameTimestamps>(eglGetProcAddress("eglGetFrameTimestampsANDROID"));
    g_ts_supported = reinterpret_cast<PFN_tsSupported>(eglGetProcAddress("eglGetFrameTimestampSupportedANDROID"));
    if (!g_next_id || !g_frame_ts) return JNI_FALSE;
    return eglSurfaceAttrib(d, s, EGL_TIMESTAMPS_ANDROID, EGL_TRUE) ? JNI_TRUE : JNI_FALSE;
}

// Id of the frame the next eglSwapBuffers will present (call before the swap); -1 when unavailable.
JNIEXPORT jlong JNICALL Java_io_github_foadsf_holoscope_Native_eglNextFrameId(JNIEnv*, jclass) {
    if (!g_next_id) return -1;
    EGLuint64KHR id = 0;
    return g_next_id(eglGetCurrentDisplay(), eglGetCurrentSurface(EGL_DRAW), &id) ? static_cast<jlong>(id) : -1;
}

// Display present time (CLOCK_MONOTONIC ns) of a frame: -2 still pending, -1 invalid/unavailable.
JNIEXPORT jlong JNICALL Java_io_github_foadsf_holoscope_Native_eglPresentTime(JNIEnv*, jclass, jlong id) {
    if (!g_frame_ts || id < 0) return -1;
    const EGLint names[1] = {EGL_DISPLAY_PRESENT_TIME_ANDROID};
    EGLnsecsANDROID v = -1;
    if (!g_frame_ts(eglGetCurrentDisplay(), eglGetCurrentSurface(EGL_DRAW), static_cast<EGLuint64KHR>(id), 1,
                    names, &v))
        return -1;
    return v == EGL_TIMESTAMP_PENDING_ANDROID ? -2 : static_cast<jlong>(v);
}

// Bit i set when timestamp kTsNames[i] is supported on the current surface (bit 6: DISPLAY_PRESENT); -1 when unknown.
JNIEXPORT jint JNICALL Java_io_github_foadsf_holoscope_Native_eglTimestampSupport(JNIEnv*, jclass) {
    if (!g_ts_supported) return -1;
    jint m = 0;
    for (int i = 0; i < 9; ++i)
        if (g_ts_supported(eglGetCurrentDisplay(), eglGetCurrentSurface(EGL_DRAW), kTsNames[i])) m |= 1 << i;
    return m;
}

// All nine timestamps of a frame (-2 pending, -1 invalid or unsupported), CLOCK_MONOTONIC ns; null on failure.
JNIEXPORT jlongArray JNICALL Java_io_github_foadsf_holoscope_Native_eglFrameTimes(JNIEnv* env, jclass, jlong id) {
    if (!g_frame_ts || id < 0) return nullptr;
    EGLnsecsANDROID v[9];
    for (auto& x : v) x = -1;
    // Query one name at a time: a call with an unsupported name fails as a whole.
    for (int i = 0; i < 9; ++i) {
        EGLnsecsANDROID one = -1;
        if (g_frame_ts(eglGetCurrentDisplay(), eglGetCurrentSurface(EGL_DRAW), static_cast<EGLuint64KHR>(id), 1,
                       &kTsNames[i], &one))
            v[i] = one;
        else
            v[i] = -3 - static_cast<EGLnsecsANDROID>(eglGetError() & 0xFFFF);  // call failed: -3 - EGL error code
    }
    jlong out[9];
    for (int i = 0; i < 9; ++i) out[i] = static_cast<jlong>(v[i]);
    jlongArray a = env->NewLongArray(9);
    if (a) env->SetLongArrayRegion(a, 0, 9, out);
    return a;
}

// Vulkan parity selftest of every GPU kernel against the CPU core; one JSON object.
JNIEXPORT jstring JNICALL Java_io_github_foadsf_holoscope_Native_vkSelftest(JNIEnv* env, jclass) {
    std::string out;
#if defined(HOLOSCOPE_HAS_VK)
    try {
        std::string err;
        auto vk = holoscope::VkCompute::create(&err);
        if (!vk) {
            out = "{\"vulkan\":false,\"error\":\"" + err + "\"}";
        } else {
            const int w = 1013, h = 757;
            std::vector<uint8_t> img(static_cast<size_t>(w) * h);
            unsigned r = 99u;
            for (auto& p : img) {
                r = r * 1103515245u + 12345u;
                p = static_cast<uint8_t>(r >> 16);
            }
            std::vector<int32_t> cpu(img.size()), gpu(img.size(), -1);
            holoscope::modified_laplacian(img.data(), w, h, w, cpu.data(), 1);
            const bool ok = holoscope::vk_modified_laplacian(*vk, img.data(), w, h, w, gpu.data(), &err);
            long long mism = 0;
            for (size_t i = 0; i < cpu.size(); ++i) mism += cpu[i] != gpu[i];
            out = "{\"vulkan\":true,\"device\":\"" + vk->device_name() + "\",\"device_type\":\"" + vk->device_type() +
                  "\",\"api\":\"" + vk->api_version() + "\",\"focus_ml\":{\"dispatch\":" + (ok ? "true" : "false") +
                  ",\"mismatches\":" + std::to_string(ok ? mism : -1) + "},\"parity\":\"" +
                  (ok && mism == 0 ? "pass" : "fail") + "\"}";
        }
    } catch (...) {
        out = "{\"vulkan\":false,\"error\":\"exception\"}";
    }
#else
    out = "{\"vulkan\":false,\"error\":\"not built\"}";
#endif
    return env->NewStringUTF(out.c_str());
}

}  // extern "C"
