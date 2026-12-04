// G-NN-DET-1: the Vulkan NN engine equals the CPU engine bit for bit on the seeded test models (every layer type,
// accumulators near the int32 bound), several image sizes and two tile sizes. Exit 77 (ctest skip) when no Vulkan
// device exists; CI treats a skip as a failure. --inject-error must fail. --selftest prints one JSON line (phone, CI).
// --model <file.hsnn> --size WxH adds a shipped model to the check.
// SPDX-License-Identifier: Apache-2.0
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

#include "../tests/nn_test_models.hpp"
#include "holoscope/nn.hpp"
#include "nn_vk.hpp"
#include "vk_compute.hpp"

using namespace holoscope;

int main(int argc, char** argv) {
    bool inject = false, selftest = false;
    std::vector<std::string> model_files;
    int mw = 256, mh = 192;
    for (int i = 1; i < argc; ++i) {
        inject |= std::strcmp(argv[i], "--inject-error") == 0;
        selftest |= std::strcmp(argv[i], "--selftest") == 0;
        if (std::strcmp(argv[i], "--model") == 0 && i + 1 < argc) model_files.push_back(argv[++i]);
        if (std::strcmp(argv[i], "--size") == 0 && i + 1 < argc && std::sscanf(argv[++i], "%dx%d", &mw, &mh) != 2)
            return 2;
    }
    std::string err;
    auto vk = VkCompute::create(&err);
    if (!vk) {
        std::printf(selftest ? "{\"nn_parity\":\"skip\",\"error\":\"%s\"}\n" : "SKIP: %s\n", err.c_str());
        return 77;
    }
    std::printf("device: %s (%s, Vulkan %s)\n", vk->device_name().c_str(), vk->device_type().c_str(),
                vk->api_version().c_str());
    struct Case {
        nn::Model m;
        std::string name;
        int w, h;
    };
    std::vector<Case> cases;
    const std::vector<nn::Model> tm = nntest::make_test_models(7);
    const int sizes[][2] = {{1, 1}, {17, 9}, {64, 48}, {333, 211}, {640, 480}};
    for (size_t i = 0; i < tm.size(); ++i)
        for (const auto& s : sizes) cases.push_back({tm[i], "test" + std::to_string(i), s[0], s[1]});
    for (const auto& f : model_files) {
        std::ifstream is(f, std::ios::binary);
        std::vector<uint8_t> bytes((std::istreambuf_iterator<char>(is)), std::istreambuf_iterator<char>());
        nn::Model m;
        if (!nn::parse_model(bytes.data(), bytes.size(), &m, &err)) {
            std::printf("FAIL: %s: %s\n", f.c_str(), err.c_str());
            return 1;
        }
        cases.push_back({m, f, mw, mh});
    }
    long long mismatches = 0, values = 0;
    for (size_t ci = 0; ci < cases.size(); ++ci) {
        const Case& c = cases[ci];
        const std::vector<int16_t> in = nntest::random_input(c.m.in_channels, c.w, c.h, 77 + ci);
        std::vector<int16_t> cpu(static_cast<size_t>(c.m.out_channels) * c.w * c.h);
        if (!nn::run_cpu(c.m, in.data(), c.w, c.h, cpu.data(), 0, 0, &err)) {
            std::printf("FAIL: cpu %s: %s\n", c.name.c_str(), err.c_str());
            return 1;
        }
        for (int tile : {0, 100}) {
            std::vector<int16_t> gpu(cpu.size(), 12345);
            // The negative control perturbs exactly one case (the first) so the expected count is known.
            if (!nn::run_vk(*vk, c.m, in.data(), c.w, c.h, gpu.data(), tile, &err, inject && ci == 0 && tile == 0)) {
                std::printf("FAIL: dispatch %s %dx%d: %s\n", c.name.c_str(), c.w, c.h, err.c_str());
                return 1;
            }
            long long mm = 0;
            for (size_t i = 0; i < cpu.size(); ++i) mm += cpu[i] != gpu[i];
            std::printf("  %s %dx%d tile %d: %lld mismatches of %zu\n", c.name.c_str(), c.w, c.h, tile, mm, cpu.size());
            mismatches += mm;
            values += static_cast<long long>(cpu.size());
        }
    }
    if (selftest)
        std::printf("{\"nn_parity\":\"%s\",\"mismatches\":%lld,\"values\":%lld,\"cases\":%zu,\"device\":\"%s\","
                    "\"device_type\":\"%s\",\"api\":\"%s\"}\n",
                    mismatches ? "fail" : "pass", mismatches, values, cases.size(), vk->device_name().c_str(),
                    vk->device_type().c_str(), vk->api_version().c_str());
    std::printf("NN-PARITY %s: %lld mismatching values of %lld\n", mismatches ? "FAIL" : "PASS", mismatches, values);
    return mismatches ? 1 : 0;
}
