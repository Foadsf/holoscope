# SPDX-License-Identifier: Apache-2.0
# Vulkan compute backend. Needs only the Vulkan headers: the loader is opened at run time. The SPIR-V is committed
# (*_spv.h); regenerate with compile_shaders.py when a shader changes (CI checks the source hashes).
include(CheckIncludeFileCXX)

set(_hsp_vk_inc "")
find_package(Vulkan QUIET)
if(Vulkan_FOUND AND Vulkan_INCLUDE_DIR)
  set(_hsp_vk_inc "${Vulkan_INCLUDE_DIR}")
  set(CMAKE_REQUIRED_INCLUDES "${Vulkan_INCLUDE_DIR}")
endif()
check_include_file_cxx(vulkan/vulkan.h HOLOSCOPE_HAVE_VULKAN_H)
unset(CMAKE_REQUIRED_INCLUDES)

if(NOT HOLOSCOPE_HAVE_VULKAN_H)
  message(STATUS "holoscope_vk: <vulkan/vulkan.h> not found; skipping the Vulkan backend")
  return()
endif()

add_library(holoscope_vk STATIC vk_compute.cpp vk_kernels.cpp nn_vk.cpp merge_vk.cpp)
target_include_directories(holoscope_vk PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
if(_hsp_vk_inc)
  target_include_directories(holoscope_vk PUBLIC "${_hsp_vk_inc}")
endif()
target_link_libraries(holoscope_vk PUBLIC holoscope_static ${CMAKE_DL_LIBS})
set_target_properties(holoscope_vk PROPERTIES POSITION_INDEPENDENT_CODE ON)
if(MSVC)
  target_compile_options(holoscope_vk PRIVATE /W4 /permissive-)
else()
  target_compile_options(holoscope_vk PRIVATE -Wall -Wextra -Wpedantic)
endif()

if(HOLOSCOPE_BUILD_TESTS)
  add_executable(test_vk_focus test_vk_focus.cpp)
  target_link_libraries(test_vk_focus PRIVATE holoscope_vk)
  add_test(NAME vk_focus_parity COMMAND test_vk_focus)
  set_tests_properties(vk_focus_parity PROPERTIES SKIP_RETURN_CODE 77)
  add_test(NAME vk_focus_negative_control COMMAND test_vk_focus --inject-error)
  set_tests_properties(vk_focus_negative_control PROPERTIES WILL_FAIL TRUE SKIP_RETURN_CODE 77)
endif()

if(HOLOSCOPE_BUILD_TESTS)
  # NN engine parity (docs/gates/NN.md, G-NN-DET-1); --inject-error must fail.
  add_executable(test_vk_nn test_vk_nn.cpp)
  target_link_libraries(test_vk_nn PRIVATE holoscope_vk)
  add_test(NAME vk_nn_parity COMMAND test_vk_nn)
  set_tests_properties(vk_nn_parity PROPERTIES SKIP_RETURN_CODE 77)
  add_test(NAME vk_nn_negative_control COMMAND test_vk_nn --inject-error)
  set_tests_properties(vk_nn_negative_control PROPERTIES WILL_FAIL TRUE SKIP_RETURN_CODE 77)
endif()

if(HOLOSCOPE_BUILD_TESTS)
  # Burst merge parity, CPU vs Vulkan, bit for bit (docs/gates/CAPTURE.md, G-TIME-4); --inject-error must fail.
  add_executable(test_vk_merge test_vk_merge.cpp)
  target_link_libraries(test_vk_merge PRIVATE holoscope_vk)
  add_test(NAME vk_merge_parity COMMAND test_vk_merge)
  set_tests_properties(vk_merge_parity PROPERTIES SKIP_RETURN_CODE 77)
  add_test(NAME vk_merge_negative_control COMMAND test_vk_merge --inject-error)
  set_tests_properties(vk_merge_negative_control PROPERTIES WILL_FAIL TRUE SKIP_RETURN_CODE 77)
endif()

if(HOLOSCOPE_BUILD_TESTS)
  # NN latency tool for the phone (docs/gates/NN.md, G-NN-LAT); not a ctest.
  add_executable(nn_bench nn_bench.cpp)
  target_link_libraries(nn_bench PRIVATE holoscope_vk)
  # Burst merge timing for G-TIME-4 (docs/gates/CAPTURE.md); not a ctest.
  add_executable(merge_bench merge_bench.cpp)
  target_link_libraries(merge_bench PRIVATE holoscope_vk)
endif()
