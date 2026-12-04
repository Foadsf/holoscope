// gpubench, OpenCL side. OpenCL is not in the NDK: the vendor ICD is opened with dlopen and only the small ABI
// subset below is used. Loader, device discovery and the per-kernel work-group check are ported from android-hpc's
// core/src/opencl_backend.cpp (https://github.com/Foadsf/android-hpc, Apache-2.0); the kernels are holoscope's
// (OpenCL C twins of core/vulkan/nn_conv.comp, bench_merge.comp, bench_sgm_*.comp, bench_focus.comp).
// SPDX-License-Identifier: Apache-2.0
#include <algorithm>
#include <cmath>
#include <cstring>
#include <string>
#include <vector>

#include "gpubench.hpp"
#include "gpubench_ahb.hpp"
#include "vk_dynlib.hpp"

namespace gpubench {
namespace {

using cl_int = int32_t;
using cl_uint = uint32_t;
using cl_ulong = uint64_t;
using cl_bool = uint32_t;
using cl_bitfield = uint64_t;
using cl_platform_id = struct _cl_platform_id*;
using cl_device_id = struct _cl_device_id*;
using cl_context = struct _cl_context*;
using cl_command_queue = struct _cl_command_queue*;
using cl_mem = struct _cl_mem*;
using cl_program = struct _cl_program*;
using cl_kernel = struct _cl_kernel*;
using cl_event = struct _cl_event*;

constexpr cl_int CL_SUCCESS = 0;
constexpr cl_bool CL_TRUE = 1;
constexpr cl_bitfield CL_MEM_READ_WRITE = 1, CL_MEM_WRITE_ONLY = 2, CL_MEM_READ_ONLY = 4, CL_MEM_COPY_HOST_PTR = 1 << 5;
constexpr cl_uint CL_DEVICE_NAME = 0x102B, CL_DRIVER_VERSION = 0x102D, CL_DEVICE_VERSION = 0x102F,
                  CL_DEVICE_EXTENSIONS = 0x1030;
constexpr cl_uint CL_PROGRAM_BUILD_LOG = 0x1183, CL_KERNEL_WORK_GROUP_SIZE = 0x11B0;
constexpr cl_bitfield CL_DEVICE_TYPE_GPU = 1 << 2;
// cl_arm_import_memory (Khronos cl_ext.h)
[[maybe_unused]] constexpr intptr_t CL_IMPORT_TYPE_ARM = 0x40B2, CL_IMPORT_TYPE_HOST_ARM = 0x40B3,
                   CL_IMPORT_TYPE_ANDROID_HARDWARE_BUFFER_ARM = 0x41E2;
[[maybe_unused]] constexpr size_t CL_IMPORT_MEMORY_WHOLE_ALLOCATION_ARM = ~size_t(0);

struct ClApi {
    holoscope::VkDynLib lib;
    cl_int (*GetPlatformIDs)(cl_uint, cl_platform_id*, cl_uint*) = nullptr;
    cl_int (*GetPlatformInfo)(cl_platform_id, cl_uint, size_t, void*, size_t*) = nullptr;
    cl_int (*GetDeviceIDs)(cl_platform_id, cl_bitfield, cl_uint, cl_device_id*, cl_uint*) = nullptr;
    cl_int (*GetDeviceInfo)(cl_device_id, cl_uint, size_t, void*, size_t*) = nullptr;
    cl_context (*CreateContext)(const intptr_t*, cl_uint, const cl_device_id*, void*, void*, cl_int*) = nullptr;
    cl_int (*ReleaseContext)(cl_context) = nullptr;
    cl_command_queue (*CreateCommandQueue)(cl_context, cl_device_id, cl_bitfield, cl_int*) = nullptr;
    cl_int (*ReleaseCommandQueue)(cl_command_queue) = nullptr;
    cl_mem (*CreateBuffer)(cl_context, cl_bitfield, size_t, void*, cl_int*) = nullptr;
    cl_int (*ReleaseMemObject)(cl_mem) = nullptr;
    cl_program (*CreateProgramWithSource)(cl_context, cl_uint, const char**, const size_t*, cl_int*) = nullptr;
    cl_int (*BuildProgram)(cl_program, cl_uint, const cl_device_id*, const char*, void*, void*) = nullptr;
    cl_int (*GetProgramBuildInfo)(cl_program, cl_device_id, cl_uint, size_t, void*, size_t*) = nullptr;
    cl_int (*ReleaseProgram)(cl_program) = nullptr;
    cl_kernel (*CreateKernel)(cl_program, const char*, cl_int*) = nullptr;
    cl_int (*ReleaseKernel)(cl_kernel) = nullptr;
    cl_int (*SetKernelArg)(cl_kernel, cl_uint, size_t, const void*) = nullptr;
    cl_int (*GetKernelWorkGroupInfo)(cl_kernel, cl_device_id, cl_uint, size_t, void*, size_t*) = nullptr;
    cl_int (*EnqueueNDRangeKernel)(cl_command_queue, cl_kernel, cl_uint, const size_t*, const size_t*, const size_t*,
                                   cl_uint, const cl_event*, cl_event*) = nullptr;
    cl_int (*EnqueueReadBuffer)(cl_command_queue, cl_mem, cl_bool, size_t, size_t, void*, cl_uint, const cl_event*,
                                cl_event*) = nullptr;
    cl_int (*EnqueueWriteBuffer)(cl_command_queue, cl_mem, cl_bool, size_t, size_t, const void*, cl_uint,
                                 const cl_event*, cl_event*) = nullptr;
    cl_int (*Finish)(cl_command_queue) = nullptr;
    void* (*GetExtensionFunctionAddressForPlatform)(cl_platform_id, const char*) = nullptr;
    cl_mem (*ImportMemoryARM)(cl_context, cl_bitfield, const intptr_t*, void*, size_t, cl_int*) = nullptr;
    std::string error, path;

    bool load() {
        std::string tried;
        for (const char* c : {
#if defined(_WIN32)
                 "OpenCL.dll"
#else
                 "libOpenCL.so", "libOpenCL.so.1", "/vendor/lib64/libOpenCL.so", "/system/vendor/lib64/libOpenCL.so",
                 "/vendor/lib64/egl/libGLES_mali.so", "/system/lib64/libOpenCL.so"
#endif
             })
            if (lib.open({c}, &tried)) {
                path = c;
                break;
            }
        if (path.empty()) {
            error = "no OpenCL runtime found (tried: " + tried + ")";
            return false;
        }
#define L(n)                                                          \
    n = reinterpret_cast<decltype(n)>(lib.sym("cl" #n));              \
    if (!n) {                                                         \
        error = std::string("missing symbol cl") + #n;                \
        return false;                                                 \
    }
        L(GetPlatformIDs) L(GetPlatformInfo) L(GetDeviceIDs) L(GetDeviceInfo) L(CreateContext) L(ReleaseContext)
        L(CreateCommandQueue) L(ReleaseCommandQueue) L(CreateBuffer) L(ReleaseMemObject) L(CreateProgramWithSource)
        L(BuildProgram) L(GetProgramBuildInfo) L(ReleaseProgram) L(CreateKernel) L(ReleaseKernel) L(SetKernelArg)
        L(GetKernelWorkGroupInfo) L(EnqueueNDRangeKernel) L(EnqueueReadBuffer) L(EnqueueWriteBuffer) L(Finish)
#undef L
        GetExtensionFunctionAddressForPlatform = reinterpret_cast<decltype(GetExtensionFunctionAddressForPlatform)>(
            lib.sym("clGetExtensionFunctionAddressForPlatform"));
        return true;
    }
};

const char* kSource = R"CLC(
int floor_shift(long p, int s) { return (int)(p >= 0 ? (p >> s) : ~((~p) >> s)); }

int requant(int acc, int m, int sh, int relu) {
    long p = (long)acc * (long)m + ((long)1 << (sh - 1));
    long v = p >= 0 ? (p >> sh) : ~((~p) >> sh);
    if (relu) v = max(v, (long)0);
    return (int)clamp(v, (long)-32768, (long)32767);
}

// Twin of core/vulkan/nn_conv.comp: one pixel, up to 16 output channels per work-item.
__kernel void conv(__global const int* src, __global const int4* wt, __global const int4* prm, __global int* dst,
                   int w, int h, int cin, int cout, int g4, int k, int relu) {
    int x = get_global_id(0), y = get_global_id(1);
    if (x >= w || y >= h) return;
    int plane = w * h, r = (k - 1) / 2, ng = min(4, g4);
    int4 a0 = prm[0], a1 = ng > 1 ? prm[1] : (int4)(0), a2 = ng > 2 ? prm[2] : (int4)(0), a3 = ng > 3 ? prm[3] : (int4)(0);
    for (int ci = 0; ci < cin; ++ci)
        for (int ky = 0; ky < k; ++ky) {
            int sy = y + ky - r;
            if (sy < 0 || sy >= h) continue;
            for (int kx = 0; kx < k; ++kx) {
                int sx = x + kx - r;
                if (sx < 0 || sx >= w) continue;
                int v = src[ci * plane + sy * w + sx];
                int wb = ((ci * k + ky) * k + kx) * g4;
                a0 += v * wt[wb];
                if (ng > 1) a1 += v * wt[wb + 1];
                if (ng > 2) a2 += v * wt[wb + 2];
                if (ng > 3) a3 += v * wt[wb + 3];
            }
        }
    int accs[16];
    vstore4(a0, 0, accs); vstore4(a1, 1, accs); vstore4(a2, 2, accs); vstore4(a3, 3, accs);
    __global const int* mp = (__global const int*)(prm + g4);
    __global const int* sp = (__global const int*)(prm + 2 * g4);
    for (int co = 0; co < cout && co < 16; ++co)
        dst[co * plane + y * w + x] = requant(accs[co], mp[co], sp[co], relu);
}

uint isqrt_u(uint v) {
    uint r = 0u, bit = 1u << 30;
    while (bit > v) bit >>= 2;
    while (bit != 0u) {
        if (v >= r + bit) { v -= r + bit; r = (r >> 1) + bit; } else { r >>= 1; }
        bit >>= 2;
    }
    return r;
}

int mweight(int d, int s16) {
    int a = abs(d) * 16;
    if (a <= 3 * s16) return 256;
    if (a >= 5 * s16) return 0;
    return (256 * (5 * s16 - a)) / (2 * s16);
}

// Twin of core/vulkan/bench_merge.comp.
__kernel void merge(__global const uint* fr, __global uint* outp, int pairs, int n, int a_q8, int b) {
    int i = get_global_id(0);
    if (i >= pairs) return;
    uint w0 = fr[i];
    int fa = (int)(w0 & 0xFFFFu), fb = (int)(w0 >> 16);
    int sa = max(1, (int)isqrt_u((uint)(((a_q8 * fa) >> 8) + b) * 256u));
    int sb = max(1, (int)isqrt_u((uint)(((a_q8 * fb) >> 8) + b) * 256u));
    int na = fa * 256, da = 256, nb = fb * 256, db = 256;
    for (int f = 1; f < n; ++f) {
        uint wv = fr[f * pairs + i];
        int va = (int)(wv & 0xFFFFu), vb = (int)(wv >> 16);
        int wa = mweight(va - fa, sa), wb = mweight(vb - fb, sb);
        na += wa * va; da += wa; nb += wb * vb; db += wb;
    }
    outp[i] = (uint)((na + da / 2) / da) | ((uint)((nb + db / 2) / db) << 16);
}

// Twins of core/vulkan/bench_sgm_{census,cost,agg,wta}.comp (hs-topo's SGM shape).
int lpx(__global const uchar* img, int base, int w, int x, int y) { return img[base + y * w + x]; }

__kernel void sgm_census(__global const uchar* img, __global uint* code, int w, int h, int view) {
    int x = get_global_id(0), y = get_global_id(1);
    if (x >= w || y >= h) return;
    int base = view * w * h;
    uint bits = 0u;
    if (x >= 2 && y >= 2 && x < w - 2 && y < h - 2) {
        int c = lpx(img, base, w, x, y), k = 0;
        for (int dy = -2; dy <= 2; ++dy)
            for (int dx = -2; dx <= 2; ++dx) {
                if (dx == 0 && dy == 0) continue;
                if (lpx(img, base, w, x + dx, y + dy) < c) bits |= 1u << k;
                ++k;
            }
    }
    code[base + y * w + x] = bits;
}

int fshift16(int p) { return p >= 0 ? (p >> 16) : ~((~p) >> 16); }

__kernel void sgm_cost(__global const uint* code, __global const int* aff, __global uchar* cost, int w, int h, int D,
                       int ns) {
    int i = get_global_id(0), wh = w * h;
    if (i >= wh) return;
    int x = i % w, y = i / w;
    bool inside = x >= 2 && y >= 2 && x < w - 2 && y < h - 2;
    uint c0 = code[i];
    for (int d = 0; d < D; ++d) {
        int cst = 192;
        if (inside) {
            int sum = 0, n = 0;
            for (int s = 0; s < ns; ++s) {
                int o = (d * ns + s) * 6;
                int u = fshift16(aff[o] * x + aff[o + 1] * y + aff[o + 2] + 32768);
                int v = fshift16(aff[o + 3] * x + aff[o + 4] * y + aff[o + 5] + 32768);
                if (u < 2 || v < 2 || u >= w - 2 || v >= h - 2) continue;
                sum += popcount(c0 ^ code[(1 + s) * wh + v * w + u]);
                ++n;
            }
            if (n > 0) cst = (sum * 8 + n / 2) / n;
        }
        cost[i * D + d] = (uchar)cst;
    }
}

__kernel void sgm_agg(__global const uchar* cost, __global ushort* S, __global const int* starts, int w, int h, int D,
                      int dx, int dy, int p1, int p2, int first, int start_off) {
    __local int Lp[512];
    __local int red[32];
    int sid = get_group_id(0), lid = get_local_id(0), per = D / 32;
    int x = starts[2 * (start_off + sid)], y = starts[2 * (start_off + sid) + 1];
    int mprev = 0;
    bool head = true;
    int lv[16];
    while (x >= 0 && y >= 0 && x < w && y < h) {
        int p = y * w + x, lmin = 1 << 30;
        for (int j = 0; j < per; ++j) {
            int d = lid * per + j;
            int c = cost[p * D + d], l = c;
            if (!head) {
                int v = Lp[d];
                if (d > 0) v = min(v, Lp[d - 1] + p1);
                if (d + 1 < D) v = min(v, Lp[d + 1] + p1);
                v = min(v, mprev + p2);
                l = c + v - mprev;
            }
            lv[j] = l;
            lmin = min(lmin, l);
            int idx = p * D + d;
            int old = first ? 0 : S[idx];
            S[idx] = (ushort)min(old + l, 65535);
        }
        barrier(CLK_LOCAL_MEM_FENCE);
        for (int j = 0; j < per; ++j) Lp[lid * per + j] = lv[j];
        red[lid] = lmin;
        barrier(CLK_LOCAL_MEM_FENCE);
        for (int s = 16; s > 0; s >>= 1) {
            if (lid < s) red[lid] = min(red[lid], red[lid + s]);
            barrier(CLK_LOCAL_MEM_FENCE);
        }
        mprev = red[0];
        head = false;
        x += dx;
        y += dy;
    }
}

__kernel void sgm_wta(__global const ushort* S, __global uint* label, int w, int h, int D) {
    int i = get_global_id(0);
    if (i >= w * h) return;
    __global const ushort* s = S + (size_t)i * D;
    int best = s[0], bl = 0;
    for (int d = 1; d < D; ++d)
        if (s[d] < best) { best = s[d]; bl = d; }
    label[i] = (uint)bl;
}

int lum(__global const uchar* px, int w, int h, int stride, int x, int y) {
    x = clamp(x, 0, w - 1);
    y = clamp(y, 0, h - 1);
    return px[(y * stride + x) * 4];
}

__kernel void focus(__global const uchar* px, __global int* tiles, int w, int h, int tiles_x, int stride) {
    __local int acc;
    if (get_local_id(0) == 0 && get_local_id(1) == 0) acc = 0;
    barrier(CLK_LOCAL_MEM_FENCE);
    int s = 0;
    for (int j = 0; j < 2; ++j)
        for (int i = 0; i < 2; ++i) {
            int x = get_group_id(0) * 16 + get_local_id(0) * 2 + i;
            int y = get_group_id(1) * 16 + get_local_id(1) * 2 + j;
            int c2 = 2 * lum(px, w, h, stride, x, y);
            s += abs(c2 - lum(px, w, h, stride, x - 1, y) - lum(px, w, h, stride, x + 1, y)) +
                 abs(c2 - lum(px, w, h, stride, x, y - 1) - lum(px, w, h, stride, x, y + 1));
        }
    atomic_add(&acc, s);
    barrier(CLK_LOCAL_MEM_FENCE);
    if (get_local_id(0) == 0 && get_local_id(1) == 0) tiles[get_group_id(1) * tiles_x + get_group_id(0)] = acc;
}
)CLC";

// Preview-only fp16 conv (cl_khr_fp16): values in units of 1/2048 of the int16 range, 16 channels as half16.
const char* kSourceF16 = R"CLC(
#pragma OPENCL EXTENSION cl_khr_fp16 : enable
__kernel void conv_h(__global const half* src, __global const half16* wt, __global const float* bias_scale,
                     __global half* dst, int w, int h, int cin) {
    int x = get_global_id(0), y = get_global_id(1);
    if (x >= w || y >= h) return;
    int plane = w * h;
    half16 acc = (half16)(0);
    for (int ci = 0; ci < cin; ++ci)
        for (int ky = 0; ky < 3; ++ky) {
            int sy = y + ky - 1;
            if (sy < 0 || sy >= h) continue;
            for (int kx = 0; kx < 3; ++kx) {
                int sx = x + kx - 1;
                if (sx < 0 || sx >= w) continue;
                acc += src[ci * plane + sy * w + sx] * wt[(ci * 3 + ky) * 3 + kx];
            }
        }
    float a[16];
    vstore16(convert_float16(acc), 0, a);
    for (int co = 0; co < 16; ++co)
        dst[co * plane + y * w + x] = (half)fmax((a[co] + bias_scale[co]) * bias_scale[16 + co], 0.0f);
}
)CLC";

std::string dev_str(ClApi& cl, cl_device_id d, cl_uint what) {
    size_t n = 0;
    if (cl.GetDeviceInfo(d, what, 0, nullptr, &n) != CL_SUCCESS || !n) return "";
    std::string s(n, '\0');
    if (cl.GetDeviceInfo(d, what, n, &s[0], nullptr) != CL_SUCCESS) return "";
    while (!s.empty() && s.back() == '\0') s.pop_back();
    return s;
}

struct Cl {
    ClApi api;
    cl_platform_id plat = nullptr;
    cl_device_id dev = nullptr;
    cl_context ctx = nullptr;
    cl_command_queue q = nullptr;
    std::string exts;
    ~Cl() {
        if (q) api.ReleaseCommandQueue(q);
        if (ctx) api.ReleaseContext(ctx);
    }
    cl_program build(const char* src, const char* opts, std::string* err) {
        cl_int e = 0;
        cl_program p = api.CreateProgramWithSource(ctx, 1, &src, nullptr, &e);
        if (!p || e != CL_SUCCESS) {
            *err = "clCreateProgramWithSource failed: " + std::to_string(e);
            return nullptr;
        }
        e = api.BuildProgram(p, 1, &dev, opts, nullptr, nullptr);
        if (e != CL_SUCCESS) {
            size_t n = 0;
            api.GetProgramBuildInfo(p, dev, CL_PROGRAM_BUILD_LOG, 0, nullptr, &n);
            std::string log(std::min<size_t>(n, 2000) + 1, '\0');
            api.GetProgramBuildInfo(p, dev, CL_PROGRAM_BUILD_LOG, log.size() - 1, &log[0], nullptr);
            *err = "OpenCL build failed (" + std::to_string(e) + "): " + log.c_str();
            api.ReleaseProgram(p);
            return nullptr;
        }
        return p;
    }
    cl_mem buf(cl_bitfield flags, size_t bytes, const void* host, std::string* err) {
        cl_int e = 0;
        cl_mem m = api.CreateBuffer(ctx, flags | (host ? CL_MEM_COPY_HOST_PTR : 0), std::max<size_t>(bytes, 16),
                                    const_cast<void*>(host), &e);
        if (!m || e != CL_SUCCESS) {
            *err = "clCreateBuffer failed: " + std::to_string(e);
            return nullptr;
        }
        return m;
    }
};

struct Kernel {
    Cl* cl = nullptr;
    cl_kernel k = nullptr;
    ~Kernel() {
        if (k) cl->api.ReleaseKernel(k);
    }
    bool make(Cl& c, cl_program p, const char* name, size_t need_wg, std::string* err) {
        cl = &c;
        cl_int e = 0;
        k = c.api.CreateKernel(p, name, &e);
        if (!k || e != CL_SUCCESS) {
            k = nullptr;
            *err = std::string("clCreateKernel(") + name + ") failed: " + std::to_string(e);
            return false;
        }
        size_t kwg = 0;  // android-hpc rule: the compiled kernel's own limit, not just the device's
        if (c.api.GetKernelWorkGroupInfo(k, c.dev, CL_KERNEL_WORK_GROUP_SIZE, sizeof kwg, &kwg, nullptr) == CL_SUCCESS &&
            kwg < need_wg) {
            *err = std::string(name) + ": CL_KERNEL_WORK_GROUP_SIZE " + std::to_string(kwg) + " < " +
                   std::to_string(need_wg);
            return false;
        }
        return true;
    }
    template <typename T>
    bool arg(cl_uint i, const T& v) {
        return cl->api.SetKernelArg(k, i, sizeof(T), &v) == CL_SUCCESS;
    }
    bool run(cl_uint dims, const size_t* gws, const size_t* lws, std::string* err) {
        const cl_int e = cl->api.EnqueueNDRangeKernel(cl->q, k, dims, nullptr, gws, lws, 0, nullptr, nullptr);
        if (e != CL_SUCCESS) *err = "clEnqueueNDRangeKernel failed: " + std::to_string(e);
        return e == CL_SUCCESS;
    }
};

size_t round_up(size_t v, size_t m) { return (v + m - 1) / m * m; }

// Same timing as the Vulkan side: e2e = one call with reps 1; kernel = (T(3) - T(1)) / 2.
template <typename Fn>
bool timed(const Options& o, Timing& t, Fn&& fn, std::string* err) {
    std::vector<double> a, b;
    bool slow = false;  // over 1 s per run: skip the 3-repetition runs (kernel time not estimated)
    for (int i = 0; i <= o.repeat; ++i) {
        auto t0 = Clock::now();
        if (!fn(1, err)) return false;
        const double ms = ms_since(t0);
        if (i) a.push_back(ms);
        else slow = ms > 1000;
        if (slow) continue;
        t0 = Clock::now();
        if (!fn(3, err)) return false;
        if (i) b.push_back(ms_since(t0));
    }
    t.e2e_ms = median(a);
    t.kernel_ms = slow ? -1 : std::max(0.0, (median(b) - t.e2e_ms) / 2);
    return true;
}

}  // namespace

void bench_opencl(const Options& o, const ConvProblem& cp, const MergeProblem& mp, const std::vector<SgmProblem>& sps,
                  const FocusProblem& fp, std::vector<Timing>& out, std::map<std::string, std::string>& info) {
    Cl cl;
    std::string err;
    auto base = [&](const char* kernel, const char* variant) {
        Timing t;
        t.backend = "opencl";
        t.kernel = kernel;
        t.variant = variant;
        return t;
    };
    auto fail_all = [&](const std::string& why) {
        for (const char* k : {"conv", "merge", "sgm", "focus"}) {
            Timing t = base(k, "int");
            t.note = why;
            out.push_back(t);
        }
    };
    if (!cl.api.load()) return fail_all(cl.api.error);
    cl_uint np = 0;
    if (cl.api.GetPlatformIDs(0, nullptr, &np) != CL_SUCCESS || !np) return fail_all("no OpenCL platforms");
    std::vector<cl_platform_id> plats(np);
    cl.api.GetPlatformIDs(np, plats.data(), nullptr);
    for (auto p : plats) {
        cl_uint nd = 0;
        if (cl.api.GetDeviceIDs(p, CL_DEVICE_TYPE_GPU, 1, &cl.dev, &nd) == CL_SUCCESS && nd) {
            cl.plat = p;
            break;
        }
    }
    if (!cl.dev) return fail_all("no OpenCL GPU device");
    cl_int e = 0;
    cl.ctx = cl.api.CreateContext(nullptr, 1, &cl.dev, nullptr, nullptr, &e);
    if (!cl.ctx) return fail_all("clCreateContext failed: " + std::to_string(e));
    cl.q = cl.api.CreateCommandQueue(cl.ctx, cl.dev, 0, &e);
    if (!cl.q) return fail_all("clCreateCommandQueue failed: " + std::to_string(e));
    cl.exts = dev_str(cl.api, cl.dev, CL_DEVICE_EXTENSIONS);
    info["opencl_device"] = dev_str(cl.api, cl.dev, CL_DEVICE_NAME);
    info["opencl_version"] = dev_str(cl.api, cl.dev, CL_DEVICE_VERSION);
    info["opencl_driver"] = dev_str(cl.api, cl.dev, CL_DRIVER_VERSION);
    info["opencl_library"] = cl.api.path;
    std::string rel;
    for (const char* x : {"cl_khr_fp16", "cl_arm_import_memory", "cl_arm_import_memory_host",
                          "cl_arm_import_memory_android_hardware_buffer", "cl_arm_import_memory_dma_buf",
                          "cl_khr_int64_base_atomics", "cl_arm_integer_dot_product_int8"})
        if (cl.exts.find(x) != std::string::npos) rel += (rel.empty() ? "" : " ") + std::string(x);
    info["opencl_relevant_extensions"] = rel.empty() ? "(none)" : rel;
    if (cl.api.GetExtensionFunctionAddressForPlatform)
        cl.api.ImportMemoryARM = reinterpret_cast<decltype(cl.api.ImportMemoryARM)>(
            cl.api.GetExtensionFunctionAddressForPlatform(cl.plat, "clImportMemoryARM"));
    if (!cl.api.ImportMemoryARM)
        cl.api.ImportMemoryARM = reinterpret_cast<decltype(cl.api.ImportMemoryARM)>(cl.api.lib.sym("clImportMemoryARM"));

    cl_program prog = cl.build(kSource, "-cl-std=CL1.2", &err);
    if (!prog) return fail_all(err);
    auto rd =[&](cl_mem m, void* dst, size_t bytes, std::string* e2) {
        const cl_int r = cl.api.EnqueueReadBuffer(cl.q, m, CL_TRUE, 0, bytes, dst, 0, nullptr, nullptr);
        if (r != CL_SUCCESS) *e2 = "clEnqueueReadBuffer failed: " + std::to_string(r);
        return r == CL_SUCCESS;
    };
    auto rel_all = [&](std::initializer_list<cl_mem> ms) {
        for (cl_mem m : ms)
            if (m) cl.api.ReleaseMemObject(m);
    };

    // ---- conv (int): one-shot (create+upload, run, read, free: the VkCompute pattern) and persistent buffers.
    {
        const size_t plane = static_cast<size_t>(cp.w) * cp.h, n = plane * cp.c;
        std::vector<std::vector<int32_t>> wt(cp.model.layers.size()), prm(cp.model.layers.size());
        int g4 = 4;
        for (size_t i = 0; i < wt.size(); ++i) pack_conv(cp.model.layers[i], wt[i], prm[i], g4);
        std::vector<int32_t> res(n);
        Kernel k;
        const bool ok_k = k.make(cl, prog, "conv", 64, &err);
        const size_t gws[2] = {round_up(static_cast<size_t>(cp.w), 8), round_up(static_cast<size_t>(cp.h), 8)};
        const size_t lws[2] = {8, 8};
        cl_mem pin = nullptr, pa = nullptr, pb = nullptr;
        std::vector<cl_mem> pw, pp;
        auto chain = [&](cl_mem in, cl_mem a, cl_mem b, const std::vector<cl_mem>& W, const std::vector<cl_mem>& P,
                         int reps, std::string* e2) -> cl_mem {
            cl_mem last = nullptr;
            for (int r = 0; r < reps; ++r) {
                cl_mem src = in;
                for (size_t i = 0; i < W.size(); ++i) {
                    cl_mem dst = (src == a) ? b : a;
                    if (!(k.arg(0, src) && k.arg(1, W[i]) && k.arg(2, P[i]) && k.arg(3, dst) && k.arg(4, cp.w) &&
                          k.arg(5, cp.h) && k.arg(6, cp.c) && k.arg(7, cp.c) && k.arg(8, g4) && k.arg(9, 3) &&
                          k.arg(10, o.perturb ? 0 : 1))) {
                        *e2 = "clSetKernelArg failed";
                        return nullptr;
                    }
                    if (!k.run(2, gws, lws, e2)) return nullptr;
                    src = last = dst;
                }
            }
            return last;
        };
        for (const char* variant : {"int", "int-persistent"}) {
            Timing t = base("conv", variant);
            const bool persistent = std::strcmp(variant, "int-persistent") == 0;
            if (!ok_k) {
                t.note = err;
                out.push_back(t);
                continue;
            }
            if (persistent) {
                pin = cl.buf(CL_MEM_READ_ONLY, n * 4, nullptr, &err);
                pa = cl.buf(CL_MEM_READ_WRITE, n * 4, nullptr, &err);
                pb = cl.buf(CL_MEM_READ_WRITE, n * 4, nullptr, &err);
                for (size_t i = 0; i < wt.size(); ++i) {
                    pw.push_back(cl.buf(CL_MEM_READ_ONLY, wt[i].size() * 4, wt[i].data(), &err));
                    pp.push_back(cl.buf(CL_MEM_READ_ONLY, prm[i].size() * 4, prm[i].data(), &err));
                }
            }
            auto run = [&](int reps, std::string* e2) {
                if (persistent) {
                    if (cl.api.EnqueueWriteBuffer(cl.q, pin, CL_TRUE, 0, n * 4, cp.in.data(), 0, nullptr, nullptr) !=
                        CL_SUCCESS) {
                        *e2 = "clEnqueueWriteBuffer failed";
                        return false;
                    }
                    cl_mem last = chain(pin, pa, pb, pw, pp, reps, e2);
                    return last && rd(last, res.data(), n * 4, e2);
                }
                cl_mem in = cl.buf(CL_MEM_READ_ONLY, n * 4, cp.in.data(), e2);
                cl_mem a = cl.buf(CL_MEM_READ_WRITE, n * 4, nullptr, e2), b = cl.buf(CL_MEM_READ_WRITE, n * 4, nullptr, e2);
                std::vector<cl_mem> W, P;
                for (size_t i = 0; i < wt.size(); ++i) {
                    W.push_back(cl.buf(CL_MEM_READ_ONLY, wt[i].size() * 4, wt[i].data(), e2));
                    P.push_back(cl.buf(CL_MEM_READ_ONLY, prm[i].size() * 4, prm[i].data(), e2));
                }
                cl_mem last = (in && a && b) ? chain(in, a, b, W, P, reps, e2) : nullptr;
                const bool ok = last && rd(last, res.data(), n * 4, e2);
                rel_all({in, a, b});
                for (auto m : W) rel_all({m});
                for (auto m : P) rel_all({m});
                return ok;
            };
            t.available = timed(o, t, run, &err);
            if (!t.available) {
                t.note = err;
            } else {
                const std::vector<int16_t> ref = ref_conv(cp);
                t.mismatches = 0;
                for (size_t i = 0; i < n; ++i) t.mismatches += ref[i] != res[i];
                t.exact = t.mismatches == 0;
            }
            out.push_back(t);
        }
        rel_all({pin, pa, pb});
        for (auto m : pw) rel_all({m});
        for (auto m : pp) rel_all({m});
    }

    // ---- conv fp16 (preview only): one layer stack in half precision, compared with the float twin.
    {
        Timing t = base("conv", "fp16");
        if (cl.exts.find("cl_khr_fp16") == std::string::npos) {
            t.note = "no cl_khr_fp16";
        } else {
            cl_program ph = cl.build(kSourceF16, "-cl-std=CL1.2", &err);
            Kernel k;
            if (!ph || !k.make(cl, ph, "conv_h", 64, &err)) {
                t.note = err;
            } else {
                const size_t plane = static_cast<size_t>(cp.w) * cp.h, n = plane * cp.c;
                auto to_half = [](float f) {  // round-to-nearest float -> IEEE half (normal range only)
                    uint32_t x;
                    std::memcpy(&x, &f, 4);
                    const uint32_t sign = (x >> 16) & 0x8000u;
                    int ex = static_cast<int>((x >> 23) & 0xFF) - 127 + 15;
                    uint32_t man = x & 0x7FFFFFu;
                    if (ex <= 0) return static_cast<uint16_t>(sign);
                    if (ex >= 31) return static_cast<uint16_t>(sign | 0x7C00u);
                    uint32_t h = sign | (static_cast<uint32_t>(ex) << 10) | (man >> 13);
                    if ((man & 0x1FFFu) > 0x1000u || ((man & 0x1FFFu) == 0x1000u && (h & 1))) ++h;
                    return static_cast<uint16_t>(h);
                };
                auto from_half = [](uint16_t h) {
                    const int ex = (h >> 10) & 0x1F;
                    const float m = static_cast<float>(h & 0x3FF);
                    float v = ex == 0 ? m * std::ldexp(1.0f, -24) : (1.0f + m / 1024.0f) * std::ldexp(1.0f, ex - 15);
                    return (h & 0x8000) ? -v : v;
                };
                std::vector<uint16_t> in(n);
                for (size_t i = 0; i < n; ++i) in[i] = to_half(static_cast<float>(cp.in[i]) / 2048.0f);
                std::vector<std::vector<uint16_t>> wt(cp.model.layers.size());
                std::vector<std::vector<float>> bs(cp.model.layers.size());
                for (size_t li = 0; li < cp.model.layers.size(); ++li) {
                    const auto& l = cp.model.layers[li];
                    wt[li].resize(static_cast<size_t>(l.cin) * 9 * 16);
                    for (int co = 0; co < 16; ++co)
                        for (int tp = 0; tp < l.cin * 9; ++tp)
                            wt[li][static_cast<size_t>(tp) * 16 + co] =
                                to_half(l.w[static_cast<size_t>(co) * l.cin * 9 + tp]);
                    bs[li].resize(32);
                    for (int co = 0; co < 16; ++co) {
                        bs[li][static_cast<size_t>(co)] = static_cast<float>(l.bias[static_cast<size_t>(co)]) / 2048.0f;
                        bs[li][static_cast<size_t>(16 + co)] =
                            static_cast<float>(l.mult[static_cast<size_t>(co)] / std::ldexp(1.0, l.shift[static_cast<size_t>(co)]));
                    }
                }
                std::vector<uint16_t> res(n);
                const size_t gws[2] = {round_up(static_cast<size_t>(cp.w), 8), round_up(static_cast<size_t>(cp.h), 8)};
                const size_t lws[2] = {8, 8};
                auto run = [&](int reps, std::string* e2) {
                    cl_mem a = cl.buf(CL_MEM_READ_WRITE, n * 2, in.data(), e2);
                    cl_mem b = cl.buf(CL_MEM_READ_WRITE, n * 2, nullptr, e2), c = cl.buf(CL_MEM_READ_WRITE, n * 2, nullptr, e2);
                    std::vector<cl_mem> W, B;
                    for (size_t i = 0; i < wt.size(); ++i) {
                        W.push_back(cl.buf(CL_MEM_READ_ONLY, wt[i].size() * 2, wt[i].data(), e2));
                        B.push_back(cl.buf(CL_MEM_READ_ONLY, bs[i].size() * 4, bs[i].data(), e2));
                    }
                    bool ok = a && b && c;
                    cl_mem last = a;
                    for (int r = 0; ok && r < reps; ++r) {
                        cl_mem src = a;
                        for (size_t i = 0; ok && i < W.size(); ++i) {
                            cl_mem dst = src == b ? c : b;
                            ok = k.arg(0, src) && k.arg(1, W[i]) && k.arg(2, B[i]) && k.arg(3, dst) && k.arg(4, cp.w) &&
                                 k.arg(5, cp.h) && k.arg(6, cp.c) && k.run(2, gws, lws, e2);
                            src = last = dst;
                        }
                    }
                    ok = ok && rd(last, res.data(), n * 2, e2);
                    rel_all({a, b, c});
                    for (auto m : W) rel_all({m});
                    for (auto m : B) rel_all({m});
                    return ok;
                };
                t.available = timed(o, t, run, &err);
                if (!t.available) {
                    t.note = err;
                } else {
                    const std::vector<float> ref = ref_conv_float(cp);
                    double mx = 0;
                    for (size_t i = 0; i < n; ++i) mx = std::max(mx, std::fabs(from_half(res[i]) * 2048.0 - ref[i]));
                    t.max_abs_err = mx;
                    t.note = "preview only: half precision, compared with the float twin (int16 units)";
                }
            }
            if (ph) cl.api.ReleaseProgram(ph);
        }
        out.push_back(t);
    }

    // ---- merge
    {
        Timing t = base("merge", "int");
        Kernel k;
        const int pairs = mp.w * mp.h / 2;
        std::vector<uint32_t> res(static_cast<size_t>(pairs));
        if (!k.make(cl, prog, "merge", 64, &err)) {
            t.note = err;
        } else {
            const size_t gws = round_up(static_cast<size_t>(pairs), 64), lws = 64;
            auto run = [&](int reps, std::string* e2) {
                cl_mem f = cl.buf(CL_MEM_READ_ONLY, mp.frames.size() * 2, mp.frames.data(), e2);
                cl_mem r = cl.buf(CL_MEM_WRITE_ONLY, res.size() * 4, nullptr, e2);
                bool ok = f && r && k.arg(0, f) && k.arg(1, r) && k.arg(2, pairs) && k.arg(3, mp.n) && k.arg(4, mp.a_q8) &&
                          k.arg(5, mp.b);
                for (int i = 0; ok && i < reps; ++i) ok = k.run(1, &gws, &lws, e2);
                ok = ok && rd(r, res.data(), res.size() * 4, e2);
                rel_all({f, r});
                return ok;
            };
            t.available = timed(o, t, run, &err);
            if (!t.available) {
                t.note = err;
            } else {
                const std::vector<uint16_t> ref = ref_merge(mp);
                t.mismatches = 0;
                for (size_t i = 0; i < ref.size(); ++i)
                    t.mismatches += ref[i] != static_cast<uint16_t>(res[i / 2] >> ((i & 1) * 16));
                t.exact = t.mismatches == 0;
            }
        }
        out.push_back(t);
    }

    // ---- sgm (hs-topo's shape): census of every view, cost, 8 aggregation paths, winner-take-all.
    for (const auto& sp : sps) {
        Timing t = base(sp.name.c_str(), "int");
        Kernel kc, kv, ka, kw;
        const size_t wh = static_cast<size_t>(sp.w) * sp.h;
        std::vector<uint32_t> lab(wh);
        if (!kc.make(cl, prog, "sgm_census", 64, &err) || !kv.make(cl, prog, "sgm_cost", 64, &err) ||
            !ka.make(cl, prog, "sgm_agg", 32, &err) || !kw.make(cl, prog, "sgm_wta", 64, &err)) {
            t.note = err;
        } else {
            const size_t g2[2] = {round_up(static_cast<size_t>(sp.w), 8), round_up(static_cast<size_t>(sp.h), 8)};
            const size_t l2[2] = {8, 8};
            const size_t g1 = round_up(wh, 64), l1 = 64, la = 32;
            auto run = [&](int reps, std::string* e2) {
                cl_mem img = cl.buf(CL_MEM_READ_ONLY, sp.luma.size(), sp.luma.data(), e2);
                cl_mem code = cl.buf(CL_MEM_READ_WRITE, wh * (1 + sp.ns) * 4, nullptr, e2);
                cl_mem aff = cl.buf(CL_MEM_READ_ONLY, sp.aff.size() * 4, sp.aff.data(), e2);
                cl_mem cost = cl.buf(CL_MEM_READ_WRITE, wh * sp.d, nullptr, e2);
                cl_mem S = cl.buf(CL_MEM_READ_WRITE, wh * sp.d * 2, nullptr, e2);
                cl_mem st = cl.buf(CL_MEM_READ_ONLY, sp.starts.size() * 4, sp.starts.data(), e2);
                cl_mem lb = cl.buf(CL_MEM_WRITE_ONLY, wh * 4, nullptr, e2);
                bool ok = img && code && aff && cost && S && st && lb;
                for (int r = 0; ok && r < reps; ++r) {
                    for (int v = 0; ok && v <= sp.ns; ++v)
                        ok = kc.arg(0, img) && kc.arg(1, code) && kc.arg(2, sp.w) && kc.arg(3, sp.h) && kc.arg(4, v) &&
                             kc.run(2, g2, l2, e2);
                    ok = ok && kv.arg(0, code) && kv.arg(1, aff) && kv.arg(2, cost) && kv.arg(3, sp.w) &&
                         kv.arg(4, sp.h) && kv.arg(5, sp.d) && kv.arg(6, sp.ns) && kv.run(1, &g1, &l1, e2);
                    for (int k = 0; ok && k < 8; ++k) {
                        const size_t ga = static_cast<size_t>(sp.start_n[k]) * 32;
                        ok = ka.arg(0, cost) && ka.arg(1, S) && ka.arg(2, st) && ka.arg(3, sp.w) && ka.arg(4, sp.h) &&
                             ka.arg(5, sp.d) && ka.arg(6, kSgmDirs[k][0]) && ka.arg(7, kSgmDirs[k][1]) &&
                             ka.arg(8, sp.p1 + (o.perturb ? 5 : 0)) && ka.arg(9, sp.p2) && ka.arg(10, k == 0 ? 1 : 0) &&
                             ka.arg(11, sp.start_off[k]) && ka.run(1, &ga, &la, e2);
                    }
                    ok = ok && kw.arg(0, S) && kw.arg(1, lb) && kw.arg(2, sp.w) && kw.arg(3, sp.h) && kw.arg(4, sp.d) &&
                         kw.run(1, &g1, &l1, e2);
                }
                ok = ok && rd(lb, lab.data(), wh * 4, e2);
                rel_all({img, code, aff, cost, S, st, lb});
                return ok;
            };
            t.available = timed(o, t, run, &err);
            if (!t.available) {
                t.note = err;
            } else {
                t.mismatches = 0;
                for (size_t i = 0; i < wh; ++i) t.mismatches += sp.ref_labels[i] != lab[i];
                t.exact = t.mismatches == 0;
            }
        }
        t.detail["volume_mb"] = std::to_string(wh * sp.d * 3 / 1000000);
        out.push_back(t);
    }

    // ---- focus: copy from the camera buffer, and (where the driver allows) import it without a copy.
    {
        const int tx = fp.w / fp.tile, ty = fp.h / fp.tile;
        std::vector<int32_t> res(static_cast<size_t>(tx) * ty);
        const std::vector<int32_t> ref = ref_focus(fp);
        Kernel k;
        const bool ok_k = k.make(cl, prog, "focus", 64, &err);
        const size_t gws[2] = {static_cast<size_t>(tx) * 8, static_cast<size_t>(ty) * 8}, lws[2] = {8, 8};
        auto check = [&](Timing& t) {
            t.mismatches = 0;
            for (size_t i = 0; i < ref.size(); ++i) t.mismatches += ref[i] != res[i];
            t.exact = t.mismatches == 0;
        };
        {
            Timing t = base("focus", "copy");
            std::vector<uint8_t> scratch;
            if (!ok_k) {
                t.note = err;
            } else {
                auto run = [&](int reps, std::string* e2) {
                    const uint8_t* frame = camera_frame(fp, scratch);
                    cl_mem img = cl.buf(CL_MEM_READ_ONLY, fp.rgba.size(), frame, e2);
                    cl_mem r = cl.buf(CL_MEM_WRITE_ONLY, res.size() * 4, nullptr, e2);
                    bool ok = img && r && k.arg(0, img) && k.arg(1, r) && k.arg(2, fp.w) && k.arg(3, fp.h) &&
                              k.arg(4, tx) && k.arg(5, fp.w);
                    for (int i = 0; ok && i < reps; ++i) ok = k.run(2, gws, lws, e2);
                    ok = ok && rd(r, res.data(), res.size() * 4, e2);
                    rel_all({img, r});
                    return ok;
                };
                t.available = timed(o, t, run, &err);
                if (t.available) check(t);
                else t.note = err;
            }
            out.push_back(t);
        }
        // Zero-copy: the kernel reads the camera buffer in place, imported per frame either as the AHardwareBuffer
        // (cl_arm_import_memory_android_hardware_buffer) or as its locked CPU mapping (cl_arm_import_memory_host).
        for (const bool via_ahb : {true, false}) {
            Timing t = base("focus", via_ahb ? "zero-copy-ahb" : "zero-copy-host");
#if GPUBENCH_HAVE_AHB
            const char* ext = via_ahb ? "cl_arm_import_memory_android_hardware_buffer" : "cl_arm_import_memory_host";
            const bool has = cl.exts.find(ext) != std::string::npos ||
                             (!via_ahb && cl.exts.find("cl_arm_import_memory ") != std::string::npos);
            if (!ok_k) {
                t.note = err;
            } else if (!has) {
                t.note = std::string("no ") + ext;
            } else if (!cl.api.ImportMemoryARM) {
                t.note = "clImportMemoryARM not exported by this driver";
            } else if (!fp.cam) {
                t.note = "no camera buffer";
            } else {
                const int stride = static_cast<int>(fp.cam->stride_px);
                const size_t bytes = static_cast<size_t>(stride) * fp.h * 4;
                auto run = [&](int reps, std::string* e2) {
                    cl_int ee = 0;
                    cl_mem img = nullptr;
                    const uint8_t* host = nullptr;
                    if (via_ahb) {
                        const intptr_t props[] = {CL_IMPORT_TYPE_ARM, CL_IMPORT_TYPE_ANDROID_HARDWARE_BUFFER_ARM, 0};
                        img = cl.api.ImportMemoryARM(cl.ctx, CL_MEM_READ_ONLY, props, fp.cam->ahb, CL_IMPORT_MEMORY_WHOLE_ALLOCATION_ARM, &ee);
                    } else {
                        host = fp.cam->lock_read();
                        if (!host) {
                            *e2 = "AHardwareBuffer_lock failed";
                            return false;
                        }
                        const intptr_t props[] = {CL_IMPORT_TYPE_ARM, CL_IMPORT_TYPE_HOST_ARM, 0};
                        img = cl.api.ImportMemoryARM(cl.ctx, CL_MEM_READ_ONLY, props, const_cast<uint8_t*>(host), bytes, &ee);
                    }
                    bool ok = img && ee == CL_SUCCESS;
                    if (!ok) *e2 = std::string("clImportMemoryARM failed: ") + std::to_string(ee);
                    cl_mem r = ok ? cl.buf(CL_MEM_WRITE_ONLY, res.size() * 4, nullptr, e2) : nullptr;
                    ok = ok && r && k.arg(0, img) && k.arg(1, r) && k.arg(2, fp.w) && k.arg(3, fp.h) && k.arg(4, tx) &&
                         k.arg(5, stride);
                    for (int i = 0; ok && i < reps; ++i) ok = k.run(2, gws, lws, e2);
                    ok = ok && rd(r, res.data(), res.size() * 4, e2);
                    rel_all({img, r});
                    if (host) fp.cam->unlock();
                    return ok;
                };
                t.available = timed(o, t, run, &err);
                if (t.available) check(t);
                else t.note = err;
            }
#else
            t.note = "AHardwareBuffer needs Android API 26+";
#endif
            out.push_back(t);
        }
    }
    cl.api.ReleaseProgram(prog);
}

}  // namespace gpubench
