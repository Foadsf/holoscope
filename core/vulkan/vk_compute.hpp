// holoscope: a small Vulkan compute runner. Loads the Vulkan loader at run time (phones without Vulkan still load the
// library), picks a compute-capable device, and runs SPIR-V kernels on host buffers. Every kernel has a CPU
// reference in the core and a parity test (lavapipe in CI, the phone's GPU on device).
// SPDX-License-Identifier: Apache-2.0
// Device selection and loader handling derived from holoscan-core (https://github.com/Foadsf/holoscan-core),
// Apache-2.0.
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>

namespace holoscope {

struct VkBufferArg {
    void* host = nullptr;     // data to upload (inputs) and/or where results are copied back (outputs)
    size_t bytes = 0;         // rounded up to 4 on the device; the copy uses exactly `bytes`
    bool upload = true;       // copy host -> device before the dispatch
    bool download = false;    // copy device -> host after it
    // run_sequence only, all optional:
    int slot = -1;            // >= 0: the device buffer stays in this slot after the call and is reused by the next
                              // call that names the slot with no more bytes (no allocation, no zero fill)
    std::function<void(void*)> fill;        // upload: writes the `bytes` into mapped device memory instead of a copy
    std::function<void(const void*)> read;  // download: reads them from mapped device memory instead of a copy
};

// One dispatch of a sequence (VkCompute::run_sequence): binding i of the kernel is buffer bufs[bindings[i]].
struct VkStep {
    const uint32_t* spirv = nullptr;
    size_t words = 0;
    std::vector<uint32_t> bindings;
    std::vector<uint8_t> push;  // at most 128 bytes
    uint32_t gx = 1, gy = 1, gz = 1;
};

class VkCompute {
public:
    ~VkCompute();
    // nullptr (with *err) when there is no usable Vulkan device. Never throws.
    static std::unique_ptr<VkCompute> create(std::string* err);

    // Runs `spirv` (entry "main", one descriptor set, binding i = bufs[i] as a storage buffer, push constants up to
    // 128 bytes) over groups gx x gy x gz and waits. Returns false with *err on any failure. Never throws.
    bool run(const uint32_t* spirv, size_t words, std::vector<VkBufferArg>& bufs, const void* push, uint32_t push_bytes,
             uint32_t gx, uint32_t gy, uint32_t gz, std::string* err);

    // Runs `steps` in order in one command buffer with a compute-to-compute memory barrier between them. Every
    // buffer is created once, uploaded (if upload) before the first step and downloaded (if download) after the
    // last, so intermediate results stay on the device. A buffer with host == nullptr and upload == false is
    // device scratch. Returns false with *err on any failure. Never throws.
    bool run_sequence(std::vector<VkBufferArg>& bufs, const std::vector<VkStep>& steps, std::string* err);

    // Allocates slot `slot` (VkBufferArg::slot) with at least `bytes`, host-cached memory if `cached` (a buffer that
    // is downloaded), and zeroes it through its mapping so the pages exist before a timed run. Never throws.
    bool reserve_slot(int slot, size_t bytes, bool cached, std::string* err);
    // Frees the buffers kept in slots (VkBufferArg::slot).
    void release_slots();

    // Device extension names (capability probes, e.g. VK_KHR_shader_float16_int8).
    std::vector<std::string> device_extensions() const;

    std::string device_name() const;
    std::string api_version() const;
    // "discrete", "integrated", "virtual", "cpu" or "other".
    std::string device_type() const;
    // Largest storage buffer a binding may have.
    uint64_t max_buffer_bytes() const;

    struct Impl;

private:
    explicit VkCompute(std::unique_ptr<Impl> impl);
    std::unique_ptr<Impl> impl_;
};

}  // namespace holoscope
