# SPDX-License-Identifier: Apache-2.0
# gpubench: Vulkan vs OpenCL vs OpenGL ES 3.1 compute on holoscope's kernels (docs/COMPUTE.md). OpenCL is opened at
# run time (no SDK needed); OpenGL ES and the AHardwareBuffer probes are Android-only. The GLES path compiles the
# same GLSL as the Vulkan SPIR-V, embedded here as text.
set(_gb_glsl "${CMAKE_CURRENT_BINARY_DIR}/gpubench_glsl.h")
set(_gb_text "// generated from core/vulkan/*.comp by core/bench/CMakeLists.txt\n#pragma once\nnamespace holoscope_glsl {\n")
foreach(_pair "kNnConv=nn_conv" "kBenchMerge=bench_merge" "kBenchSgmCensus=bench_sgm_census" "kBenchSgmCost=bench_sgm_cost"
         "kBenchSgmAgg=bench_sgm_agg" "kBenchSgmWta=bench_sgm_wta" "kBenchFocus=bench_focus")
  string(REPLACE "=" ";" _kv "${_pair}")
  list(GET _kv 0 _name)
  list(GET _kv 1 _file)
  set(_src "${CMAKE_CURRENT_SOURCE_DIR}/../vulkan/${_file}.comp")
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${_src}")
  file(READ "${_src}" _body)
  string(APPEND _gb_text "inline const char* const ${_name} = R\"GLSL(${_body})GLSL\";\n")
endforeach()
string(APPEND _gb_text "}  // namespace holoscope_glsl\n")
file(WRITE "${_gb_glsl}.tmp" "${_gb_text}")
configure_file("${_gb_glsl}.tmp" "${_gb_glsl}" COPYONLY)

add_executable(gpubench gpubench_main.cpp gpubench_common.cpp gpubench_vk.cpp gpubench_cl.cpp gpubench_gles.cpp)
target_include_directories(gpubench PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}" "${CMAKE_CURRENT_BINARY_DIR}")
target_link_libraries(gpubench PRIVATE holoscope_vk ${CMAKE_DL_LIBS})
if(ANDROID)
  target_link_libraries(gpubench PRIVATE EGL GLESv3 android)
endif()
if(MSVC)
  target_compile_options(gpubench PRIVATE /W4 /permissive-)
else()
  target_compile_options(gpubench PRIVATE -Wall -Wextra)
endif()
