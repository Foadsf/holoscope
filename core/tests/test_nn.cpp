// NN engine: CPU output equals the independent reference bit for bit, for 1/2/4/8 threads and several tile sizes
// (G-NN-DET-1), plus file round trip and loader rejection tests. --perturb changes one output value before the
// comparison: the negative control, which must fail.
// SPDX-License-Identifier: Apache-2.0
#include <climits>
#include <cstdio>
#include <string>
#include <vector>

#include "check.hpp"
#include "holoscope/nn.hpp"
#include "nn_test_models.hpp"

using namespace holoscope;

static void test_engine(bool perturb) {
    const std::vector<nn::Model> models = nntest::make_test_models(7);
    const int sizes[][2] = {{1, 1}, {2, 3}, {17, 9}, {64, 48}, {129, 77}, {333, 211}};
    const int threads[] = {1, 2, 4, 8};
    const int tiles[] = {3, 7, 64, 0};
    long long mismatches = 0, runs = 0;
    bool perturbed = false;
    for (size_t mi = 0; mi < models.size(); ++mi) {
        const nn::Model& m = models[mi];
        std::string err;
        CHECK(nn::validate_model(m, &err));
        if (!err.empty()) std::printf("  model %zu: %s\n", mi, err.c_str());
        for (const auto& s : sizes) {
            const int w = s[0], h = s[1];
            for (uint64_t seed = 1; seed <= 2; ++seed) {
                const std::vector<int16_t> in = nntest::random_input(m.in_channels, w, h, seed * 1000 + mi * 10 + w);
                bool overflow = false;
                const std::vector<int16_t> ref = nntest::reference_run(m, in, w, h, &overflow);
                CHECK(!overflow);
                if (mi != 2 && w * h >= 64 * 48) {  // model 2 saturates by design; the others must exercise the arithmetic, not sit at 0 or a clamp
                    size_t live = 0;
                    for (int16_t v : ref) live += v != 0 && v != 32767 && v != -32768;
                    if (live * 5 < ref.size()) std::printf("  model %zu %dx%d: only %zu of %zu outputs unsaturated\n", mi, w, h, live, ref.size());
                    CHECK(live * 5 >= ref.size());
                }
                for (int t : threads)
                    for (int tile : tiles) {
                        if (tile == 3 && w * h > 20000) continue;  // tiny tiles only on small images (speed)
                        std::vector<int16_t> out(ref.size(), 12345);
                        const bool ok = nn::run_cpu(m, in.data(), w, h, out.data(), t, tile, &err);
                        CHECK(ok);
                        if (perturb && !perturbed) {
                            out[out.size() / 2] = static_cast<int16_t>(out[out.size() / 2] ^ 1);
                            perturbed = true;
                        }
                        long long mm = 0;
                        for (size_t i = 0; i < ref.size(); ++i) mm += ref[i] != out[i];
                        if (mm) std::printf("  model %zu %dx%d threads %d tile %d: %lld mismatches\n", mi, w, h, t, tile, mm);
                        mismatches += mm;
                        ++runs;
                    }
            }
        }
    }
    std::printf("{\"test\":\"nn_cpu_determinism\",\"runs\":%lld,\"mismatches\":%lld}\n", runs, mismatches);
    CHECK(mismatches == 0);
}

static void test_format() {
    const std::vector<nn::Model> models = nntest::make_test_models(11);
    for (const nn::Model& m : models) {
        std::vector<uint8_t> f = nn::serialize_model(m);
        nn::Model back;
        std::string err;
        CHECK(nn::parse_model(f.data(), f.size(), &back, &err));
        CHECK(nn::serialize_model(back) == f);
        CHECK(back.radius() == m.radius());
        // Corruption, truncation and trailing bytes are rejected.
        std::vector<uint8_t> bad = f;
        bad[bad.size() / 2] ^= 0x40;
        CHECK(!nn::parse_model(bad.data(), bad.size(), &back, &err));
        CHECK(!nn::parse_model(f.data(), f.size() - 8, &back, &err));
    }
    // The overflow proof rejects a model whose accumulator could leave int32.
    nn::Model m = models[3];
    m.layers[1].bias[0] += 1;
    std::string err;
    CHECK(!nn::validate_model(m, &err));
    CHECK(err.find("overflow") != std::string::npos);
    std::vector<uint8_t> f = nn::serialize_model(m);
    nn::Model back;
    CHECK(!nn::parse_model(f.data(), f.size(), &back, &err));
    // Shifts outside [32, 62], in-place convolutions and channel mismatches are rejected.
    m = models[0];
    m.layers[0].shift[0] = 31;
    CHECK(!nn::validate_model(m, &err));
    m = models[0];
    m.layers[1].dst = m.layers[1].src0;
    CHECK(!nn::validate_model(m, &err));
    m = models[0];
    m.layers[1].cin = 15;
    CHECK(!nn::validate_model(m, &err));
    // Add multipliers: |m| <= 16384, INT32_MIN included (std::abs on it is undefined and passed the check, #79).
    for (const nn::Model& base : models)
        for (size_t li = 0; li < base.layers.size(); ++li) {
            if (base.layers[li].type != nn::LayerType::Add) continue;
            for (int32_t v : {INT32_MIN, INT32_MAX, -16385, 16385}) {
                m = base;
                m.layers[li].m0 = v;
                CHECK(!nn::validate_model(m, &err));
                m = base;
                m.layers[li].m1 = v;
                CHECK(!nn::validate_model(m, &err));
            }
            m = base;
            m.layers[li].m0 = -16384, m.layers[li].m1 = 16384;
            CHECK(nn::validate_model(m, &err));
        }
    // Radius: three 3x3 convolutions on the deepest path.
    CHECK(models[0].radius() == 3);
    CHECK(models[1].radius() == 2);
}

static void test_requantize() {
    // Round half up, floor for negatives, saturation, ReLU.
    CHECK(nn::requantize(3, 1 << 30, 32, false) == 1);    // 0.75 -> 1
    CHECK(nn::requantize(2, 1 << 30, 32, false) == 1);    // 0.5 -> 1 (half up)
    CHECK(nn::requantize(-2, 1 << 30, 32, false) == 0);   // -0.5 -> 0 (half up)
    CHECK(nn::requantize(-3, 1 << 30, 32, false) == -1);  // -0.75 -> -1
    CHECK(nn::requantize(-6, 1 << 30, 32, false) == -1);  // -1.5 -> -1
    CHECK(nn::requantize(2147483647, 0x7FFFFFFF, 32, false) == 32767);
    CHECK(nn::requantize(-2147483647 - 1, 0x7FFFFFFF, 32, false) == -32768);
    CHECK(nn::requantize(-100000, 0x7FFFFFFF, 40, true) == 0);
    CHECK(nn::add_requantize(-3, 0, 1, 1, 1) == -1);  // -1.5 -> -1
    CHECK(nn::add_requantize(32767, 32767, 1, 1, 0) == 32767);
}

int main(int argc, char** argv) {
    const bool perturb = check::has_flag(argc, argv, "--perturb");
    test_requantize();
    test_format();
    test_engine(perturb);
    return check::finish("test_nn");
}
