// SPDX-License-Identifier: Apache-2.0
// JNI bridge of the capture engine (NativeRaw.java -> c_api_capture.h): RAW bursts, DNG, noise model, merge.
// Kept apart from jni_bridge.cpp so the capture engine does not edit the shared bridge. No C++ exception crosses.
#include <jni.h>

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <string>
#include <vector>

#include "holoscope/c_api_capture.h"

namespace {

// Standard UTF-8 of a UTF-16 string, a lone surrogate as '?' (Python's str.encode("utf-8", "replace")). JNI's
// GetStringUTFChars gives modified UTF-8 instead (a character past U+FFFF as two 3-byte surrogates), which differs
// from the twin's DNG and PNG text bytes (issue #101).
std::string utf8(const jchar* u, size_t n) {
    std::string out;
    out.reserve(n);
    for (size_t i = 0; i < n; ++i) {
        uint32_t c = u[i];
        if (c >= 0xD800 && c <= 0xDBFF && i + 1 < n && u[i + 1] >= 0xDC00 && u[i + 1] <= 0xDFFF) {
            c = 0x10000 + ((c - 0xD800) << 10) + (u[++i] - 0xDC00);
        } else if (c >= 0xD800 && c <= 0xDFFF) {
            c = '?';
        }
        if (c < 0x80) {
            out.push_back(static_cast<char>(c));
        } else if (c < 0x800) {
            out.push_back(static_cast<char>(0xC0 | (c >> 6)));
            out.push_back(static_cast<char>(0x80 | (c & 0x3F)));
        } else if (c < 0x10000) {
            out.push_back(static_cast<char>(0xE0 | (c >> 12)));
            out.push_back(static_cast<char>(0x80 | ((c >> 6) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | (c & 0x3F)));
        } else {
            out.push_back(static_cast<char>(0xF0 | (c >> 18)));
            out.push_back(static_cast<char>(0x80 | ((c >> 12) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | ((c >> 6) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | (c & 0x3F)));
        }
    }
    return out;
}

std::string jstr(JNIEnv* env, jstring s) {
    if (!s) return {};
    const jsize n = env->GetStringLength(s);
    std::vector<jchar> u(static_cast<size_t>(n));
    if (n > 0) env->GetStringRegion(s, 0, n, u.data());
    return utf8(u.data(), u.size());
}

// Element i of a String[], its local reference released (a long array must not fill the local reference table).
std::string jstr_at(JNIEnv* env, jobjectArray a, jsize i) {
    auto s = static_cast<jstring>(env->GetObjectArrayElement(a, i));
    struct Del {
        JNIEnv* env;
        jobject o;
        ~Del() {
            if (o) env->DeleteLocalRef(o);
        }
    } del{env, s};
    return jstr(env, s);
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

// DngPack.java layout: see NUM_* there. Strings: make, model, unique model, software, datetime, description.
constexpr int kNum = 82;
constexpr int kStr = 6;

struct MetaHolder {
    hsp_dng_meta m{};
    std::string s[kStr];
};

bool unpack(JNIEnv* env, jdoubleArray num, jobjectArray str, MetaHolder& h) {
    if (!num || !str || env->GetArrayLength(num) < kNum || env->GetArrayLength(str) < kStr) return false;
    std::vector<double> v(kNum);
    env->GetDoubleArrayRegion(num, 0, kNum, v.data());
    hsp_dng_meta& m = h.m;
    m.width = static_cast<int>(v[0]);
    m.height = static_cast<int>(v[1]);
    m.cfa = static_cast<int>(v[2]);
    for (int i = 0; i < 4; ++i) m.black[i] = v[3 + i];
    m.white = v[7];
    for (int i = 0; i < 9; ++i) {
        m.color_matrix1[i] = v[8 + i];
        m.color_matrix2[i] = v[17 + i];
        m.forward_matrix1[i] = v[26 + i];
        m.forward_matrix2[i] = v[35 + i];
        m.calibration1[i] = v[44 + i];
        m.calibration2[i] = v[53 + i];
    }
    m.illuminant1 = static_cast<int>(v[62]);
    m.illuminant2 = static_cast<int>(v[63]);
    m.has_matrix2 = static_cast<int>(v[64]);
    m.has_forward = static_cast<int>(v[65]);
    for (int i = 0; i < 3; ++i) m.as_shot_neutral[i] = v[66 + i];
    m.orientation = static_cast<int>(v[69]);
    m.exposure_s = v[70];
    m.fnumber = v[71];
    m.focal_mm = v[72];
    m.iso = static_cast<int>(v[73]);
    m.baseline_exposure = v[74];
    m.noise_n = static_cast<int>(v[75]);
    for (int i = 0; i < 6; ++i) m.noise_profile[i] = v[76 + i];
    for (int i = 0; i < kStr; ++i) h.s[i] = jstr_at(env, str, i);
    m.make = h.s[0].c_str();
    m.model = h.s[1].c_str();
    m.unique_model = h.s[2].c_str();
    m.software = h.s[3].c_str();
    m.datetime = h.s[4].c_str();
    m.description = h.s[5].c_str();
    return true;
}

}  // namespace

extern "C" {

#define JFN(name) Java_io_github_foadsf_holoscope_NativeRaw_##name

JNIEXPORT jlong JNICALL JFN(burstNew)(JNIEnv*, jclass, jint w, jint h, jint white) {
    return reinterpret_cast<jlong>(hsp_burst_new(w, h, white));
}

JNIEXPORT void JNICALL JFN(burstFree)(JNIEnv*, jclass, jlong b) { hsp_burst_free(reinterpret_cast<void*>(b)); }

JNIEXPORT jint JNICALL JFN(burstAdd)(JNIEnv* env, jclass, jlong b, jobject plane, jint row_stride_bytes, jint x0,
                                     jint y0, jfloatArray black, jdouble exposure_s, jint iso) {
    if (!b || !plane || !black || env->GetArrayLength(black) < 4 || (row_stride_bytes & 1) || x0 < 0 || y0 < 0 ||
        ((x0 | y0) & 1))
        return HSP_ERR_ARG;
    const uint8_t* p = static_cast<const uint8_t*>(env->GetDirectBufferAddress(plane));
    const jlong cap = env->GetDirectBufferCapacity(plane);
    if (!p || cap <= 0) return HSP_ERR_ARG;
    const int w = hsp_burst_width(reinterpret_cast<void*>(b)), h = hsp_burst_height(reinterpret_cast<void*>(b));
    if (w <= 0 || h <= 0) return HSP_ERR_ARG;
    // rows of the window must not overlap (a negative stride would also wrap the pointer arithmetic below), and the
    // window must lie inside the plane: last byte of its last row; 64-bit throughout
    const jlong row = (static_cast<jlong>(x0) + w) * 2;
    if (row_stride_bytes <= 0 || row_stride_bytes < row) return HSP_ERR_ARG;
    const jlong last = (static_cast<jlong>(y0) + h - 1) * row_stride_bytes + row;
    if (last > cap) return HSP_ERR_ARG;
    float bl[4];
    env->GetFloatArrayRegion(black, 0, 4, bl);
    const uint16_t* origin =
        reinterpret_cast<const uint16_t*>(p + static_cast<size_t>(y0) * row_stride_bytes + static_cast<size_t>(x0) * 2);
    return hsp_burst_add(reinterpret_cast<void*>(b), origin, row_stride_bytes / 2, bl, exposure_s, iso);
}

JNIEXPORT jint JNICALL JFN(burstDrop)(JNIEnv*, jclass, jlong b, jint i) {
    return hsp_burst_drop(reinterpret_cast<void*>(b), i);
}

JNIEXPORT jint JNICALL JFN(burstFrameStats)(JNIEnv* env, jclass, jlong b, jint i, jdoubleArray out8) {
    if (!out8 || env->GetArrayLength(out8) < 8) return HSP_ERR_ARG;
    double st[8];
    const int rc = hsp_burst_frame_stats(reinterpret_cast<void*>(b), i, st);
    if (rc == HSP_OK) env->SetDoubleArrayRegion(out8, 0, 8, st);
    return rc;
}

JNIEXPORT jint JNICALL JFN(burstFrameDng)(JNIEnv* env, jclass, jlong b, jint i, jstring path, jdoubleArray num,
                                          jobjectArray str) {
    return guard<jint>(HSP_ERR_INTERNAL, [&]() -> jint {
        MetaHolder h;
        if (!unpack(env, num, str, h)) return HSP_ERR_ARG;
        return hsp_burst_frame_dng(reinterpret_cast<void*>(b), i, jstr(env, path).c_str(), &h.m);
    });
}

JNIEXPORT jint JNICALL JFN(burstPtc)(JNIEnv* env, jclass, jlong b, jint i, jint j, jint tile, jdoubleArray mean,
                                     jdoubleArray var) {
    if (!mean || !var) return HSP_ERR_ARG;
    const int cap = std::min(env->GetArrayLength(mean), env->GetArrayLength(var));
    return guard<jint>(HSP_ERR_INTERNAL, [&]() -> jint {
        std::vector<double> m(static_cast<size_t>(cap)), v(static_cast<size_t>(cap));
        const int n = hsp_burst_ptc(reinterpret_cast<void*>(b), i, j, tile, m.data(), v.data(), cap);
        if (n > 0) {
            const int k = std::min(n, cap);
            env->SetDoubleArrayRegion(mean, 0, k, m.data());
            env->SetDoubleArrayRegion(var, 0, k, v.data());
        }
        return n;
    });
}

JNIEXPORT jint JNICALL JFN(fitPtc)(JNIEnv* env, jclass, jdoubleArray mean, jdoubleArray var, jint n, jint bins,
                                   jdoubleArray out4) {
    if (!mean || !var || !out4 || n < 0 || env->GetArrayLength(mean) < n || env->GetArrayLength(var) < n ||
        env->GetArrayLength(out4) < 4)
        return HSP_ERR_ARG;
    return guard<jint>(HSP_ERR_INTERNAL, [&]() -> jint {
        std::vector<double> m(static_cast<size_t>(n)), v(static_cast<size_t>(n));
        env->GetDoubleArrayRegion(mean, 0, n, m.data());
        env->GetDoubleArrayRegion(var, 0, n, v.data());
        double o[4] = {0, 0, 0, 0};
        const int rc = hsp_fit_ptc(m.data(), v.data(), n, bins, o);
        env->SetDoubleArrayRegion(out4, 0, 4, o);
        return rc;
    });
}

JNIEXPORT jint JNICALL JFN(fitNoise)(JNIEnv* env, jclass, jdoubleArray iso, jdoubleArray slope, jdoubleArray icpt,
                                     jdoubleArray out3) {
    if (!iso || !slope || !icpt || !out3 || env->GetArrayLength(out3) < 3) return HSP_ERR_ARG;
    const int n = env->GetArrayLength(iso);
    if (env->GetArrayLength(slope) < n || env->GetArrayLength(icpt) < n) return HSP_ERR_ARG;
    return guard<jint>(HSP_ERR_INTERNAL, [&]() -> jint {
        std::vector<double> a(static_cast<size_t>(n)), s(static_cast<size_t>(n)), c(static_cast<size_t>(n));
        env->GetDoubleArrayRegion(iso, 0, n, a.data());
        env->GetDoubleArrayRegion(slope, 0, n, s.data());
        env->GetDoubleArrayRegion(icpt, 0, n, c.data());
        hsp_noise nm{};
        const int rc = hsp_fit_noise(a.data(), s.data(), c.data(), n, &nm);
        const double o[3] = {nm.shot_per_iso, nm.read_per_iso2, nm.read_floor};
        env->SetDoubleArrayRegion(out3, 0, 3, o);
        return rc;
    });
}

JNIEXPORT jint JNICALL JFN(burstMerge)(JNIEnv* env, jclass, jlong b, jint slot, jintArray idx, jint ref_pos,
                                       jdoubleArray noise3, jboolean align, jdoubleArray stats8, jintArray offsets) {
    if (!idx || !noise3 || env->GetArrayLength(noise3) < 3) return HSP_ERR_ARG;
    const int n = env->GetArrayLength(idx);
    return guard<jint>(HSP_ERR_INTERNAL, [&]() -> jint {
        std::vector<int> ix(static_cast<size_t>(n));
        env->GetIntArrayRegion(idx, 0, n, ix.data());
        double nz[3];
        env->GetDoubleArrayRegion(noise3, 0, 3, nz);
        hsp_noise nm{nz[0], nz[1], nz[2]};
        double st[8] = {0, 0, 0, 0, 0, 0, 0, 0};
        std::vector<int> off(2 * static_cast<size_t>(n), 0);
        const int rc = hsp_burst_merge(reinterpret_cast<void*>(b), slot, ix.data(), n, ref_pos, &nm, align ? 1 : 0,
                                       st, off.data());
        if (stats8 && env->GetArrayLength(stats8) >= 8) env->SetDoubleArrayRegion(stats8, 0, 8, st);
        if (offsets && env->GetArrayLength(offsets) >= 2 * static_cast<jlong>(n))
            env->SetIntArrayRegion(offsets, 0, 2 * n, off.data());
        return rc;
    });
}

// "ok: <device>" when the GPU merge is ready for bursts of n frames of w x h, else "cpu: <why>".
JNIEXPORT jstring JNICALL JFN(mergePrepare)(JNIEnv* env, jclass, jint w, jint h, jint n) {
    char info[256] = {0};
    const int rc = hsp_merge_prepare(w, h, n, info, sizeof(info));
    return guard<jstring>(nullptr, [&] {
        return env->NewStringUTF((std::string(rc == HSP_OK ? "ok: " : "cpu: ") + info).c_str());
    });
}

// t8: backend (0 CPU, 1 Vulkan), grey, align, global, weights, merge, gpu, gpu_io ms; returns why the CPU ran ("").
JNIEXPORT jstring JNICALL JFN(burstMergeInfo)(JNIEnv* env, jclass, jlong b, jint slot, jdoubleArray t8) {
    if (!t8 || env->GetArrayLength(t8) < 8) return nullptr;
    double t[8] = {0, 0, 0, 0, 0, 0, 0, 0};
    char why[256] = {0};
    if (hsp_burst_merge_info(reinterpret_cast<void*>(b), slot, t, why, sizeof(why)) != HSP_OK) return nullptr;
    env->SetDoubleArrayRegion(t8, 0, 8, t);
    return env->NewStringUTF(why);
}

JNIEXPORT jint JNICALL JFN(burstMergedDng)(JNIEnv* env, jclass, jlong b, jint slot, jstring path, jdoubleArray num,
                                           jobjectArray str, jdouble scale, jdouble offset) {
    return guard<jint>(HSP_ERR_INTERNAL, [&]() -> jint {
        MetaHolder h;
        if (!unpack(env, num, str, h)) return HSP_ERR_ARG;
        return hsp_burst_merged_dng(reinterpret_cast<void*>(b), slot, jstr(env, path).c_str(), &h.m, scale, offset);
    });
}

// Super-resolution (raw_sr.hpp). noise3 nullable; stats16 and frames10 (10 per frame) as in c_api_capture.h.
JNIEXPORT jint JNICALL JFN(burstSr)(JNIEnv* env, jclass, jlong b, jintArray idx, jint ref_pos, jint cfa,
                                    jdoubleArray noise3, jdoubleArray stats16, jdoubleArray frames10) {
    if (!idx) return HSP_ERR_ARG;
    const int n = env->GetArrayLength(idx);
    return guard<jint>(HSP_ERR_INTERNAL, [&]() -> jint {
        std::vector<int> ix(static_cast<size_t>(n));
        env->GetIntArrayRegion(idx, 0, n, ix.data());
        hsp_noise nm{0, 0, 0};
        const bool have_nm = noise3 && env->GetArrayLength(noise3) >= 3;
        if (have_nm) {
            double nz[3];
            env->GetDoubleArrayRegion(noise3, 0, 3, nz);
            nm = hsp_noise{nz[0], nz[1], nz[2]};
        }
        double st[16] = {0};
        std::vector<double> fr(10 * static_cast<size_t>(n), 0.0);
        const int rc = hsp_burst_sr(reinterpret_cast<void*>(b), ix.data(), n, ref_pos, cfa, have_nm ? &nm : nullptr,
                                    st, fr.data());
        if (stats16 && env->GetArrayLength(stats16) >= 16) env->SetDoubleArrayRegion(stats16, 0, 16, st);
        if (frames10 && env->GetArrayLength(frames10) >= 10 * static_cast<jlong>(n))
            env->SetDoubleArrayRegion(frames10, 0, 10 * n, fr.data());
        return rc;
    });
}

JNIEXPORT jint JNICALL JFN(burstSrProgress)(JNIEnv*, jclass, jlong b) {
    return hsp_burst_sr_progress(reinterpret_cast<void*>(b));
}

// wb3, ccm9 (row-major); either path may be null; gainOut (nullable, 1): the render gain used.
JNIEXPORT jint JNICALL JFN(burstSrPng)(JNIEnv* env, jclass, jlong b, jstring srPath, jstring basePath,
                                       jdoubleArray wb3, jdoubleArray ccm9, jdouble ppm, jstring text,
                                       jdoubleArray gainOut) {
    if (!wb3 || !ccm9 || env->GetArrayLength(wb3) < 3 || env->GetArrayLength(ccm9) < 9) return HSP_ERR_ARG;
    double wb[3], ccm[9], g = 0;
    env->GetDoubleArrayRegion(wb3, 0, 3, wb);
    env->GetDoubleArrayRegion(ccm9, 0, 9, ccm);
    return guard<jint>(HSP_ERR_INTERNAL, [&]() -> jint {
        const std::string sp = jstr(env, srPath), bp = jstr(env, basePath), tx = jstr(env, text);
        const int rc = hsp_burst_sr_png(reinterpret_cast<void*>(b), srPath ? sp.c_str() : nullptr,
                                        basePath ? bp.c_str() : nullptr, wb, ccm, ppm, text ? tx.c_str() : nullptr, &g);
        if (gainOut && env->GetArrayLength(gainOut) >= 1) env->SetDoubleArrayRegion(gainOut, 0, 1, &g);
        return rc;
    });
}

// The merged slot rendered at half resolution (hsp_burst_merged_render) and written as an 8-bit RGB PNG with the
// iTXt pairs kv (key, value, ...). out4: compression used, render ms, PNG ms, 0.
JNIEXPORT jint JNICALL JFN(burstMergedPreview)(JNIEnv* env, jclass, jlong b, jint slot, jint cfa, jdoubleArray gains4,
                                               jdoubleArray ccm9, jdouble white, jboolean hdr, jstring path,
                                               jobjectArray kv, jdoubleArray out4) {
    void* bp = reinterpret_cast<void*>(b);
    if (!bp || !gains4 || !ccm9 || !path || env->GetArrayLength(gains4) < 4 || env->GetArrayLength(ccm9) < 9)
        return HSP_ERR_ARG;
    const int w = hsp_burst_width(bp), h = hsp_burst_height(bp);
    if (w < 2 || h < 2) return HSP_ERR_ARG;
    try {
        double g[4], m[9];
        env->GetDoubleArrayRegion(gains4, 0, 4, g);
        env->GetDoubleArrayRegion(ccm9, 0, 9, m);
        std::vector<uint8_t> rgb(static_cast<size_t>(w / 2) * (h / 2) * 3);
        double compress = 0;
        const auto t0 = std::chrono::steady_clock::now();
        int rc = hsp_burst_merged_render(bp, slot, cfa, g, m, white, hdr ? 1 : 0, rgb.data(), &compress);
        if (rc != HSP_OK) return rc;
        const auto t1 = std::chrono::steady_clock::now();
        std::string text;
        const int n = kv ? env->GetArrayLength(kv) : 0;
        for (int i = 0; i + 1 < n; i += 2) {
            text += jstr_at(env, kv, i);
            text.push_back('\0');
            text += jstr_at(env, kv, i + 1);
            text.push_back('\0');
        }
        text.push_back('\0');
        rc = hsp_write_png(jstr(env, path).c_str(), rgb.data(), w / 2, h / 2, 3, 8, 0, text.data(), 1);
        const auto t2 = std::chrono::steady_clock::now();
        if (out4 && env->GetArrayLength(out4) >= 4) {
            const double o[4] = {compress, std::chrono::duration<double, std::milli>(t1 - t0).count(),
                                 std::chrono::duration<double, std::milli>(t2 - t1).count(), 0};
            env->SetDoubleArrayRegion(out4, 0, 4, o);
        }
        return rc;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

JNIEXPORT jint JNICALL JFN(burstMergedPhoto)(JNIEnv* env, jclass, jlong b, jint slot, jint cfa, jdoubleArray gains4,
                                             jdoubleArray ccm9, jdouble white, jdouble sigma, jstring path,
                                             jobjectArray kv, jdoubleArray info11) {
    void* bp = reinterpret_cast<void*>(b);
    if (!bp || !gains4 || !ccm9 || !path || env->GetArrayLength(gains4) < 4 || env->GetArrayLength(ccm9) < 9)
        return HSP_ERR_ARG;
    const int w = hsp_burst_width(bp), h = hsp_burst_height(bp);
    if (w < 2 || h < 2) return HSP_ERR_ARG;
    try {
        double g[4], m[9], info[11] = {0};
        env->GetDoubleArrayRegion(gains4, 0, 4, g);
        env->GetDoubleArrayRegion(ccm9, 0, 9, m);
        std::vector<uint8_t> rgb(static_cast<size_t>(w) * h * 3);
        int rc = hsp_burst_merged_photo(bp, slot, cfa, g, m, white, sigma, rgb.data(), info);
        if (rc != HSP_OK) return rc;
        std::string text;
        const int n = kv ? env->GetArrayLength(kv) : 0;
        for (int i = 0; i + 1 < n; i += 2) {
            text += jstr_at(env, kv, i);
            text.push_back('\0');
            text += jstr_at(env, kv, i + 1);
            text.push_back('\0');
        }
        text.push_back('\0');
        const auto t0 = std::chrono::steady_clock::now();
        rc = hsp_write_png(jstr(env, path).c_str(), rgb.data(), w, h, 3, 8, 0, text.data(), 1);
        info[10] = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
        if (info11 && env->GetArrayLength(info11) >= 11) env->SetDoubleArrayRegion(info11, 0, 11, info);
        return rc;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}
}  // extern "C"
