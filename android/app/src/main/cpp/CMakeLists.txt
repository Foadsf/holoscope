# holoscope app: JNI bridge + the shared C++ core + the Vulkan compute backend (headers from the NDK sysroot;
# libvulkan.so is opened at run time, so phones without Vulkan still load the library).
cmake_minimum_required(VERSION 3.18)
project(holoscope_app LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

set(HOLOSCOPE_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(HOLOSCOPE_BUILD_CAPI OFF CACHE BOOL "" FORCE)
set(HOLOSCOPE_VULKAN ON CACHE BOOL "" FORCE)
get_filename_component(HSP_CORE_DIR "${CMAKE_CURRENT_LIST_DIR}/../../../../../core" ABSOLUTE)
add_subdirectory(${HSP_CORE_DIR} ${CMAKE_CURRENT_BINARY_DIR}/core)
# The processing runs on the phone: optimise the core even in debug builds (a later -O wins over AGP's -O0).
target_compile_options(holoscope_static PRIVATE -O2)
if(TARGET holoscope_vk)
  target_compile_options(holoscope_vk PRIVATE -O2)
endif()

add_library(holoscope_jni SHARED jni_bridge.cpp ${HSP_CORE_DIR}/src/c_api.cpp jni_raw.cpp ${HSP_CORE_DIR}/src/c_api_capture.cpp)
target_include_directories(holoscope_jni PRIVATE ${HSP_CORE_DIR}/include)
target_link_libraries(holoscope_jni PRIVATE holoscope_static android log EGL)
if(TARGET holoscope_vk)
  target_link_libraries(holoscope_jni PRIVATE holoscope_vk)
  target_compile_definitions(holoscope_jni PRIVATE HOLOSCOPE_HAS_VK=1)
else()
  message(WARNING "holoscope_vk not built: the app computes on the CPU only")
endif()
target_compile_options(holoscope_jni PRIVATE -Wall -Wextra -O2)
target_compile_definitions(holoscope_jni PRIVATE __ANDROID_UNAVAILABLE_SYMBOLS_ARE_WEAK__)
# 16 KB page-size devices (Android 15+): LOAD segments aligned to 0x4000; harmless on 4 KB devices.
target_link_options(holoscope_jni PRIVATE -Wl,-z,max-page-size=16384 -Wl,-z,common-page-size=16384
  -Wl,--gc-sections -Wl,--build-id=none)
