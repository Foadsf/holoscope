// NN engine latency on the device: times nn::run_cpu and nn::run_vk on a model file or a synthetic plain-conv model,
// host buffer in to host buffer out, median of --repeat runs after one warm-up. One JSON line per backend.
//   nn_bench --size 2016x1512 [--model f.hsnn | --arch IN:HIDDENxLAYERS:OUT] [--threads 4] [--tile 0]
//            [--repeat 5] [--backend cpu|vk|both]
// SPDX-License-Identifier: Apache-2.0
#include <algorithm>
#include <chrono>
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

static double now_ms() {
    return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

int main(int argc, char** argv) {
    int w = 2016, h = 1512, threads = 4, tile = 0, repeat = 5, cin = 5, hid = 16, layers = 4, cout = 4;
    std::string model_file, backend = "both";
    for (int i = 1; i + 1 < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--size") std::sscanf(argv[++i], "%dx%d", &w, &h);
        else if (a == "--model") model_file = argv[++i];
        else if (a == "--arch") std::sscanf(argv[++i], "%d:%dx%d:%d", &cin, &hid, &layers, &cout);
        else if (a == "--threads") threads = std::atoi(argv[++i]);
        else if (a == "--tile") tile = std::atoi(argv[++i]);
        else if (a == "--repeat") repeat = std::max(1, std::atoi(argv[++i]));
        else if (a == "--backend") backend = argv[++i];
    }
    nn::Model m;
    std::string err, name;
    if (!model_file.empty()) {
        std::ifstream is(model_file, std::ios::binary);
        std::vector<uint8_t> bytes((std::istreambuf_iterator<char>(is)), std::istreambuf_iterator<char>());
        if (!nn::parse_model(bytes.data(), bytes.size(), &m, &err)) {
            std::printf("{\"error\":\"%s\"}\n", err.c_str());
            return 1;
        }
        name = model_file;
    } else {
        // Plain chain of 3x3 convs: cin -> hid (layers-1 times hid -> hid) -> cout, ReLU between, random weights.
        nntest::Rng r(1);
        m.in_channels = cin;
        m.out_channels = cout;
        m.num_slots = 3;
        int src = 0, c = cin;
        for (int l = 0; l < layers; ++l) {
            const bool last = l + 1 == layers;
            const int dst = src == 1 ? 2 : 1;
            m.layers.push_back(nntest::conv(r, src, dst, c, last ? cout : hid, 3, !last, 20, 38, 40));
            c = last ? cout : hid;
            src = dst;
        }
        m.out_slot = src;
        name = "arch " + std::to_string(cin) + ":" + std::to_string(hid) + "x" + std::to_string(layers) + ":" +
               std::to_string(cout);
    }
    if (!nn::validate_model(m, &err)) {
        std::printf("{\"error\":\"%s\"}\n", err.c_str());
        return 1;
    }
    const std::vector<int16_t> in = nntest::random_input(m.in_channels, w, h, 2);
    std::vector<int16_t> out_cpu(static_cast<size_t>(m.out_channels) * w * h), out_vk(out_cpu.size());
    const double gmac = static_cast<double>(m.macs_per_pixel()) * w * h / 1e9;
    auto bench = [&](const char* be, auto&& fn) {
        std::vector<double> t;
        for (int i = 0; i <= repeat; ++i) {
            const double t0 = now_ms();
            if (!fn()) return false;
            if (i > 0) t.push_back(now_ms() - t0);  // run 0 is the warm-up
        }
        std::sort(t.begin(), t.end());
        const double med = t[t.size() / 2];
        std::printf("{\"backend\":\"%s\",\"model\":\"%s\",\"w\":%d,\"h\":%d,\"threads\":%d,\"tile\":%d,"
                    "\"median_ms\":%.1f,\"min_ms\":%.1f,\"max_ms\":%.1f,\"runs\":%d,\"gmac\":%.3f,\"gmac_per_s\":%.2f}\n",
                    be, name.c_str(), w, h, threads, tile, med, t.front(), t.back(), repeat, gmac, gmac / (med / 1000.0));
        std::fflush(stdout);
        return true;
    };
    if (backend == "cpu" || backend == "both")
        if (!bench("cpu", [&] { return nn::run_cpu(m, in.data(), w, h, out_cpu.data(), threads, tile, &err); })) {
            std::printf("{\"error\":\"cpu: %s\"}\n", err.c_str());
            return 1;
        }
    if (backend == "vk" || backend == "both") {
        auto vk = VkCompute::create(&err);
        if (!vk) {
            std::printf("{\"backend\":\"vk\",\"error\":\"%s\"}\n", err.c_str());
            return 77;
        }
        if (!bench("vk", [&] { return nn::run_vk(*vk, m, in.data(), w, h, out_vk.data(), tile, &err); })) {
            std::printf("{\"error\":\"vk: %s\"}\n", err.c_str());
            return 1;
        }
        if (backend == "both") {
            long long mm = 0;
            for (size_t i = 0; i < out_cpu.size(); ++i) mm += out_cpu[i] != out_vk[i];
            std::printf("{\"cpu_vs_vk_mismatches\":%lld,\"device\":\"%s\"}\n", mm, vk->device_name().c_str());
        }
    }
    // G-NN-LAT peak resident memory: the whole process (input, every backend's output and working buffers).
    if (std::FILE* f = std::fopen("/proc/self/status", "r")) {
        char line[256];
        while (std::fgets(line, sizeof line, f))
            if (!std::strncmp(line, "VmHWM:", 6)) {
                std::printf("{\"peak_rss_mb\":%.1f,\"scope\":\"whole process, all backends run\"}\n",
                            std::atof(line + 6) / 1024.0);
                break;
            }
        std::fclose(f);
    }
    return 0;
}
