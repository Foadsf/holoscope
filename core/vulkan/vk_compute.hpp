// holoscope: a small Vulkan compute runner. Loads the Vulkan loader at run time (phones without Vulkan still load the
// library), picks a compute-capable device, and runs SPIR-V kernels on host buffers. Every kernel has a CPU
// reference in the core and a parity test (lavapipe in CI, the phone's GPU on device).
// SPDX-License-Identifier: Apache-2.0
// Device selection and loader handling derived from holoscan-core (https://github.com/Foadsf/holoscan-core),
// Apache-2.0.
#pragma once

#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

namespace holoscope {

struct VkBufferArg {
    void* host = nullptr;     // data to upload (inputs) and/or where results are copied back (outputs)
    size_t bytes = 0;         // rounded up to 4 on the device; the copy uses exactly `bytes`
    bool upload = true;       // copy host -> device before the dispatch
    bool download = false;    // copy device -> host after it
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
