foreach(t test_capture test_focus test_topo_dff test_measure test_raw test_raw_render test_raw_sr test_sharpen test_parallel)
  add_executable(${t} ${t}.cpp)
  target_link_libraries(${t} PRIVATE holoscope_static)
  add_test(NAME ${t} COMMAND ${t} ${CMAKE_CURRENT_BINARY_DIR})
endforeach()

# Negative controls: the same checks fed a deliberately wrong input must fail.
add_test(NAME test_capture_negative COMMAND test_capture ${CMAKE_CURRENT_BINARY_DIR} --corrupt)
add_test(NAME test_focus_negative COMMAND test_focus ${CMAKE_CURRENT_BINARY_DIR} --swap)
add_test(NAME test_measure_negative COMMAND test_measure --wrong-orientation)
set_tests_properties(test_capture_negative test_focus_negative test_measure_negative PROPERTIES WILL_FAIL TRUE)

# NN engine (docs/gates/NN.md, G-NN-DET-1): CPU vs independent reference over threads and tiles; --perturb must fail.
add_executable(test_nn test_nn.cpp)
target_link_libraries(test_nn PRIVATE holoscope_static)
add_test(NAME test_nn COMMAND test_nn)
add_test(NAME test_nn_negative COMMAND test_nn --perturb)
set_tests_properties(test_nn_negative PROPERTIES WILL_FAIL TRUE)

# Depth from focus: reversed focus distances must fail the depth check.
add_test(NAME test_topo_dff_negative COMMAND test_topo_dff --swap)
set_tests_properties(test_topo_dff_negative PROPERTIES WILL_FAIL TRUE)

# Multi-view (ported from holoscan-core with its tests and negative controls).
foreach(t test_mv_sweep test_mv_dense_fill test_mv_tsdf test_mv_parallel test_mv_readout test_mv_stereo_ba test_mv_ply
          test_mv_degenerate)
  add_executable(${t} topo_mv/${t}.cpp)
  target_link_libraries(${t} PRIVATE holoscope_topo_mv)
  target_include_directories(${t} PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/../src)
  add_test(NAME ${t} COMMAND ${t} ${CMAKE_CURRENT_BINARY_DIR})
endforeach()
set_tests_properties(test_mv_degenerate PROPERTIES TIMEOUT 120)  # its cases used to loop forever (issue #90)
add_test(NAME test_mv_sweep_negative COMMAND test_mv_sweep ${CMAKE_CURRENT_BINARY_DIR} --wrong-baseline)
add_test(NAME test_mv_tsdf_negative COMMAND test_mv_tsdf ${CMAKE_CURRENT_BINARY_DIR} --wrong-radius)
add_test(NAME test_mv_dense_fill_coarse_negative COMMAND test_mv_dense_fill ${CMAKE_CURRENT_BINARY_DIR} --no-coarse)
add_test(NAME test_mv_dense_fill_free_space_negative COMMAND test_mv_dense_fill ${CMAKE_CURRENT_BINARY_DIR} --no-free-space)
add_test(NAME test_mv_parallel_negative COMMAND test_mv_parallel ${CMAKE_CURRENT_BINARY_DIR} --reorder)
add_test(NAME test_mv_readout_negative COMMAND test_mv_readout ${CMAKE_CURRENT_BINARY_DIR} --off)
add_test(NAME test_mv_stereo_ba_negative COMMAND test_mv_stereo_ba ${CMAKE_CURRENT_BINARY_DIR} --bias)
set_tests_properties(test_mv_sweep_negative test_mv_tsdf_negative test_mv_dense_fill_coarse_negative
                     test_mv_dense_fill_free_space_negative test_mv_parallel_negative test_mv_readout_negative
                     test_mv_stereo_ba_negative PROPERTIES WILL_FAIL TRUE)

add_test(NAME test_raw_negative COMMAND test_raw --no-align)
set_tests_properties(test_raw_negative PROPERTIES WILL_FAIL TRUE)

# Super-resolution: a burst without motion fed to the checks that expect resolution gain must fail.
add_test(NAME test_raw_sr_negative COMMAND test_raw_sr --still)
set_tests_properties(test_raw_sr_negative PROPERTIES WILL_FAIL TRUE)

# RAW preview: rendering every CFA layout as RGGB must fail.
add_test(NAME test_raw_render_negative COMMAND test_raw_render --wrong-cfa)
set_tests_properties(test_raw_render_negative PROPERTIES WILL_FAIL TRUE)
add_test(NAME test_sharpen_negative COMMAND test_sharpen --no-sharpen)
set_tests_properties(test_sharpen_negative PROPERTIES WILL_FAIL TRUE)
