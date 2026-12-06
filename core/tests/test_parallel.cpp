// holoscope: parallel.hpp (determinism, the default thread count, exceptions from workers) and the MCAP writer's
// close after a failed write (issue #92).
// SPDX-License-Identifier: Apache-2.0
#include <cstdint>
#include <cstdio>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

#include "check.hpp"
#include "holoscope/mcap_writer.hpp"
#include "holoscope/parallel.hpp"

#if defined(__linux__)
#include <dirent.h>
#endif

using namespace holoscope;

namespace {

// Per-task partials combined in task order: the same bits for any thread count.
void test_deterministic() {
    std::vector<double> ref;
    for (int threads : {1, 2, 3, 8}) {
        std::vector<double> part(97);
        parallel_tasks(97, threads, [&](int i) {
            double s = 0;
            for (int k = 0; k < 1000; ++k) s += 1.0 / (1.0 + i * 1000 + k);
            part[static_cast<size_t>(i)] = s;
        });
        if (ref.empty()) ref = part;
        CHECK(part == ref);
    }
}

// hsp_set_threads(0) restores the hardware count (c_api.h); it used to keep the last value set.
void test_default_threads() {
    const int hw = hardware_threads();
    CHECK(hw >= 1 && hw <= 8);
    set_default_threads(3);
    CHECK(default_threads() == 3);
    set_default_threads(0);
    CHECK(default_threads() == hw);
    set_default_threads(-2);
    CHECK(default_threads() == hw);
}

// An exception in a task reaches the caller after every thread is joined (it used to call std::terminate from the
// worker thread), and the pool works again afterwards.
void test_exception() {
    for (int threads : {1, 4}) {
        bool caught = false;
        try {
            parallel_tasks(64, threads, [](int i) {
                if (i == 17) throw std::runtime_error("task 17");
            });
        } catch (const std::runtime_error& e) {
            caught = std::string(e.what()) == "task 17";
        }
        CHECK(caught);
        int ran = 0;
        std::vector<int> hit(64, 0);
        parallel_tasks(64, threads, [&](int i) { hit[static_cast<size_t>(i)] = 1; });
        for (int h : hit) ran += h;
        CHECK(ran == 64);
    }
}

#if defined(__linux__)
int open_fds() {
    int n = 0;
    if (DIR* d = opendir("/proc/self/fd")) {
        while (readdir(d)) ++n;
        closedir(d);
    }
    return n;
}
#endif

// close() after a failed write still closes the file (it returned false and left the FILE open). /dev/full fails
// every write that reaches the device; Linux only (CI's core job).
void test_mcap_close_after_failure() {
#if defined(__linux__)
    const int before = open_fds();
    {
        McapWriter w;
        CHECK(w.open("/dev/full", "holoscope", "test"));
        const std::string big(1 << 20, 'x');  // larger than any stdio buffer: written through at once
        w.add_metadata("big", {{"v", big}});
        CHECK(w.failed());
        CHECK(!w.close());
        CHECK(!w.is_open());
        CHECK(open_fds() == before);
    }
    CHECK(open_fds() == before);
    std::printf("  mcap: descriptors %d before, %d after a failed write and close\n", before, open_fds());
#else
    std::printf("  mcap: close-after-failure check runs on Linux only\n");
#endif
}

}  // namespace

int main() {
    test_deterministic();
    test_default_threads();
    test_exception();
    test_mcap_close_after_failure();
    return check::finish("test_parallel");
}
