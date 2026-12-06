cmake_minimum_required(VERSION 3.18)
project(holoscope_core VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release)
endif()

option(HOLOSCOPE_BUILD_TESTS "Build the core unit tests" ON)
option(HOLOSCOPE_BUILD_CAPI "Build the shared C API library used by the Python tools" ON)
option(HOLOSCOPE_VULKAN "Build the Vulkan compute backend (needs Vulkan headers; the loader is opened at run time)" ON)

add_library(holoscope_static STATIC
  src/crc32.cpp
  src/mcap_writer.cpp
  src/capture.cpp
  src/focus.cpp
  src/nn_model.cpp
  src/nn_cpu.cpp
  src/topo_dff.cpp
  src/image_io.cpp
src/measure.cpp
  src/dng.cpp
  src/raw_merge.cpp
  src/raw_sr.cpp
  src/raw_render.cpp
  src/sharpen.cpp
)
target_include_directories(holoscope_static PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include)
find_package(Threads REQUIRED)
target_link_libraries(holoscope_static PUBLIC Threads::Threads)
# zlib is optional (system library on Android and Linux): without it PNG files use stored deflate blocks.
find_package(ZLIB QUIET)
if(ZLIB_FOUND)
  target_link_libraries(holoscope_static PRIVATE ZLIB::ZLIB)
  target_compile_definitions(holoscope_static PRIVATE HOLOSCOPE_HAVE_ZLIB=1)
endif()
set_target_properties(holoscope_static PROPERTIES POSITION_INDEPENDENT_CODE ON)
if(WIN32)
  target_compile_definitions(holoscope_static PUBLIC _CRT_SECURE_NO_WARNINGS _USE_MATH_DEFINES)
endif()
if(MSVC)
  target_compile_options(holoscope_static PRIVATE /W4 /permissive-)
else()
  target_compile_options(holoscope_static PRIVATE -Wall -Wextra -Wpedantic)
endif()

# Multi-view reconstruction ported from holoscan-core (pose stage and CPU dense stage), namespace holoscope_mv.
add_library(holoscope_topo_mv STATIC
  src/topo_mv/linalg.cpp src/topo_mv/lm.cpp src/topo_mv/json.cpp src/topo_mv/imu.cpp src/topo_mv/tracker.cpp
  src/topo_mv/keyframes.cpp src/topo_mv/sfm.cpp src/topo_mv/viba.cpp src/topo_mv/scale.cpp src/topo_mv/geometry.cpp
  src/topo_mv/census.cpp src/topo_mv/sgm.cpp src/topo_mv/dense_fill.cpp src/topo_mv/image_ops.cpp src/topo_mv/tsdf.cpp
  src/topo_mv/ply.cpp src/topo_mv/micro.cpp
)
target_include_directories(holoscope_topo_mv PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/src)
target_link_libraries(holoscope_topo_mv PUBLIC Threads::Threads)
set_target_properties(holoscope_topo_mv PROPERTIES POSITION_INDEPENDENT_CODE ON)
if(WIN32)
  target_compile_definitions(holoscope_topo_mv PUBLIC _CRT_SECURE_NO_WARNINGS _USE_MATH_DEFINES)
endif()
# c_api.cpp calls into holoscope_mv, and builds that compile c_api.cpp themselves (the app's JNI library) link only
# holoscope_static: carry the multi-view library with it.
target_link_libraries(holoscope_static PUBLIC holoscope_topo_mv)
if(HOLOSCOPE_BUILD_CAPI)
  add_library(holoscope SHARED src/c_api.cpp src/c_api_capture.cpp)
  target_link_libraries(holoscope PRIVATE holoscope_static holoscope_topo_mv)
  target_compile_definitions(holoscope PRIVATE HOLOSCOPE_BUILDING_CAPI)
  set_target_properties(holoscope PROPERTIES CXX_VISIBILITY_PRESET hidden)
endif()

if(HOLOSCOPE_BUILD_TESTS)
  enable_testing()
  add_subdirectory(tests)
endif()

if(HOLOSCOPE_VULKAN)
  add_subdirectory(vulkan)
endif()

# GPU backend benchmark (docs/COMPUTE.md); off by default, built for the phone run.
option(HOLOSCOPE_GPUBENCH "Build gpubench (Vulkan vs OpenCL vs OpenGL ES compute)" OFF)
if(HOLOSCOPE_GPUBENCH AND TARGET holoscope_vk)
  add_subdirectory(bench)
endif()
