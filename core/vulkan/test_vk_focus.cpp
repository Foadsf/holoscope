// Parity of the Vulkan modified Laplacian with the CPU core on several image sizes (odd sizes, padded strides).
// Exit 77 (ctest skip) when no Vulkan device exists; CI treats a skip as a failure. --inject-error must fail.
// --selftest prints one JSON line (used on the phone and in CI).
// SPDX-License-Identifier: Apache-2.0
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "holoscope/focus.hpp"
#include "vk_compute.hpp"
#include "vk_kernels.hpp"

using namespace holoscope;

int main(int argc, char** argv) {
    bool inject = false, selftest = false;
    for (int i = 1; i < argc; ++i) {
        inject |= std::strcmp(argv[i], "--inject-error") == 0;
        selftest |= std::strcmp(argv[i], "--selftest") == 0;
    }
    std::string err;
    auto vk = VkCompute::create(&err);
    if (!vk) {
        std::printf(selftest ? "{\"parity\":\"skip\",\"error\":\"%s\"}\n" : "SKIP: %s\n", err.c_str());
        return 77;
    }
    std::printf("device: %s (%s, Vulkan %s)\n", vk->device_name().c_str(), vk->device_type().c_str(),
                vk->api_version().c_str());
    const int sizes[][3] = {{1, 1, 1}, {17, 9, 17}, {64, 48, 67}, {333, 211, 336}, {1024, 768, 1024}};
    long long mismatches = 0;
    for (const auto& s : sizes) {
        const int w = s[0], h = s[1], stride = s[2];
        std::vector<uint8_t> img(static_cast<size_t>(stride) * h);
        unsigned r = 12345u + static_cast<unsigned>(w);
        for (auto& p : img) {
            r = r * 1103515245u + 12345u;
            p = static_cast<uint8_t>(r >> 16);
        }
        std::vector<int32_t> cpu(static_cast<size_t>(w) * h), gpu(cpu.size(), -1);
        modified_laplacian(img.data(), w, h, stride, cpu.data(), 1);
        if (!vk_modified_laplacian(*vk, img.data(), w, h, stride, gpu.data(), &err, inject)) {
            std::printf("FAIL: dispatch %dx%d: %s\n", w, h, err.c_str());
            return 1;
        }
        long long m = 0;
        for (size_t i = 0; i < cpu.size(); ++i) m += cpu[i] != gpu[i];
        std::printf("  %dx%d stride %d: %lld mismatches\n", w, h, stride, m);
        mismatches += m;
    }
    if (selftest)
        std::printf("{\"parity\":\"%s\",\"mismatches\":%lld,\"device\":\"%s\",\"device_type\":\"%s\"}\n",
                    mismatches ? "fail" : "pass", mismatches, vk->device_name().c_str(), vk->device_type().c_str());
    std::printf("%s: %lld total mismatches\n", mismatches ? "FAIL" : "PASS", mismatches);
    return mismatches ? 1 : 0;
}
