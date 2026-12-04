// SPDX-License-Identifier: Apache-2.0
// Derived from holoscan-core (https://github.com/Foadsf/holoscan-core), Apache-2.0.
// Minimal run-time library loader. Loaded driver libraries are deliberately never unloaded:
// Android GPU drivers keep background threads and TLS destructors alive past dlclose().
#pragma once

#include <string>
#include <vector>

#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#else
#include <dlfcn.h>
#endif

namespace holoscope {

class VkDynLib {
 public:
  // Tries each candidate in order; returns true on the first that loads.
  bool open(const std::vector<std::string>& candidates, std::string* tried) {
    for (const auto& c : candidates) {
#if defined(_WIN32)
      h_ = reinterpret_cast<void*>(LoadLibraryA(c.c_str()));
#else
      h_ = dlopen(c.c_str(), RTLD_NOW | RTLD_LOCAL);
#endif
      if (tried) *tried += (tried->empty() ? "" : ", ") + c;
      if (h_) return true;
    }
    return false;
  }

  void* sym(const char* name) const {
    if (!h_) return nullptr;
#if defined(_WIN32)
    return reinterpret_cast<void*>(GetProcAddress(reinterpret_cast<HMODULE>(h_), name));
#else
    return dlsym(h_, name);
#endif
  }

 private:
  void* h_ = nullptr;  // intentionally leaked, see above
};

}  // namespace holoscope
