// holoscope: deterministic data parallelism.
// Work is split into fixed tasks whose boundaries do not depend on the thread count, each task writes only its own
// outputs, and any reduction combines per-task partials in task order. So every result is bit-identical for any
// number of threads (tested in tests/test_parallel.cpp). Same rule as holoscan-core's parallel.hpp; new code.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <exception>
#include <mutex>
#include <thread>
#include <vector>

namespace holoscope {

// The hardware thread count capped at 8.
inline int hardware_threads() {
    const unsigned hw = std::thread::hardware_concurrency();
    return static_cast<int>(std::min(8u, hw ? hw : 1u));
}

namespace detail {
inline std::atomic<int>& default_threads_slot() {
    static std::atomic<int> n{hardware_threads()};
    return n;
}
}  // namespace detail

// Threads used when a caller passes 0. Set by the app (the big cores) or a tool; defaults to hardware_threads(). Atomic:
// set from one thread while workers read it on others (issue #92).
inline int default_threads() { return detail::default_threads_slot().load(std::memory_order_relaxed); }
// n > 0 sets the default; n <= 0 restores hardware_threads() (hsp_set_threads(0), c_api.h).
inline void set_default_threads(int n) {
    detail::default_threads_slot().store(n > 0 ? n : hardware_threads(), std::memory_order_relaxed);
}

// Runs fn(task) for task in [0, num_tasks) on up to `threads` threads (0 = default_threads()). Tasks are claimed
// dynamically; determinism comes from fn writing only task-owned outputs. An exception from fn stops further tasks
// being claimed, every thread is joined, and the first exception is rethrown on the calling thread, where the C ABI's
// guards turn it into an error code (it used to reach std::terminate from a worker thread, issue #92).
template <typename Fn>
void parallel_tasks(int num_tasks, int threads, Fn&& fn) {
    if (num_tasks <= 0) return;
    int t = threads > 0 ? threads : default_threads();
    t = std::max(1, std::min(t, num_tasks));
    if (t == 1) {
        for (int i = 0; i < num_tasks; ++i) fn(i);
        return;
    }
    std::atomic<int> next{0};
    std::exception_ptr error;
    std::mutex error_mutex;
    auto worker = [&] {
        try {
            for (int i = next.fetch_add(1); i < num_tasks; i = next.fetch_add(1)) fn(i);
        } catch (...) {
            next.store(num_tasks);  // the other threads stop at their next claim
            std::lock_guard<std::mutex> lock(error_mutex);
            if (!error) error = std::current_exception();
        }
    };
    std::vector<std::thread> pool;
    pool.reserve(static_cast<size_t>(t - 1));
    for (int i = 1; i < t; ++i) pool.emplace_back(worker);
    worker();
    for (auto& th : pool) th.join();
    if (error) std::rethrow_exception(error);
}

// Rows [0, height) in fixed bands of `band` rows: fn(y0, y1).
template <typename Fn>
void parallel_rows(int height, int band, int threads, Fn&& fn) {
    if (height <= 0) return;
    band = std::max(1, band);
    const int tasks = (height + band - 1) / band;
    parallel_tasks(tasks, threads, [&](int i) { fn(i * band, std::min(height, (i + 1) * band)); });
}

}  // namespace holoscope
