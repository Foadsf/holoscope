// gpubench: an RGBA8 AHardwareBuffer standing in for a camera buffer (Android API 26+), filled by the CPU.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <cstring>
#include <string>

#if defined(__ANDROID__) && __ANDROID_API__ >= 26
#include <android/hardware_buffer.h>
#define GPUBENCH_HAVE_AHB 1

namespace gpubench {

struct CameraBuffer {
    AHardwareBuffer* ahb = nullptr;
    uint32_t stride_px = 0;
    std::string error;

    bool create(const uint8_t* rgba, int w, int h) {
        AHardwareBuffer_Desc d{};
        d.width = static_cast<uint32_t>(w);
        d.height = static_cast<uint32_t>(h);
        d.layers = 1;
        d.format = AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM;
        d.usage = AHARDWAREBUFFER_USAGE_CPU_WRITE_OFTEN | AHARDWAREBUFFER_USAGE_CPU_READ_OFTEN |
                  AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE;
        if (AHardwareBuffer_allocate(&d, &ahb) != 0 || !ahb) {
            error = "AHardwareBuffer_allocate failed";
            return false;
        }
        AHardwareBuffer_describe(ahb, &d);
        stride_px = d.stride;
        void* p = nullptr;
        if (AHardwareBuffer_lock(ahb, AHARDWAREBUFFER_USAGE_CPU_WRITE_OFTEN, -1, nullptr, &p) != 0 || !p) {
            error = "AHardwareBuffer_lock failed";
            return false;
        }
        for (int y = 0; y < h; ++y)
            std::memcpy(static_cast<uint8_t*>(p) + static_cast<size_t>(y) * stride_px * 4,
                        rgba + static_cast<size_t>(y) * w * 4, static_cast<size_t>(w) * 4);
        AHardwareBuffer_unlock(ahb, nullptr);
        return true;
    }
    // CPU view for the copy paths (the camera frame as the CPU sees it). Unlock after use.
    const uint8_t* lock_read() {
        void* p = nullptr;
        if (AHardwareBuffer_lock(ahb, AHARDWAREBUFFER_USAGE_CPU_READ_OFTEN, -1, nullptr, &p) != 0) return nullptr;
        return static_cast<const uint8_t*>(p);
    }
    void unlock() { AHardwareBuffer_unlock(ahb, nullptr); }
    ~CameraBuffer() {
        if (ahb) AHardwareBuffer_release(ahb);
    }
};

}  // namespace gpubench
#else
#define GPUBENCH_HAVE_AHB 0
#endif
