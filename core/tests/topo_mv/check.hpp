// Minimal test helpers: CHECK records failures, finish() maps them to the process exit code.
// SPDX-License-Identifier: Apache-2.0
// Ported from holoscan-core (https://github.com/Foadsf/holoscan-core) core/tests/check.hpp at 0dda201, Apache-2.0: namespace and include paths changed, code unchanged.
#pragma once

#include <cstdio>
#include <cstring>

namespace check {
inline int& failures() {
    static int n = 0;
    return n;
}
inline int finish(const char* name) {
    if (failures() == 0) std::printf("%s: PASS\n", name);
    else std::printf("%s: FAIL (%d)\n", name, failures());
    return failures() == 0 ? 0 : 1;
}
inline bool has_flag(int argc, char** argv, const char* flag) {
    for (int i = 1; i < argc; ++i)
        if (std::strcmp(argv[i], flag) == 0) return true;
    return false;
}
}  // namespace check

#define CHECK(cond)                                                                 \
    do {                                                                            \
        if (!(cond)) {                                                              \
            std::printf("  CHECK failed at %s:%d: %s\n", __FILE__, __LINE__, #cond); \
            ++check::failures();                                                    \
        }                                                                           \
    } while (0)
