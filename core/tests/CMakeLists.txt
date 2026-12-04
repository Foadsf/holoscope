foreach(t test_capture test_focus test_topo_dff)
  add_executable(${t} ${t}.cpp)
  target_link_libraries(${t} PRIVATE holoscope_static)
  add_test(NAME ${t} COMMAND ${t} ${CMAKE_CURRENT_BINARY_DIR})
endforeach()

# Negative controls: the same checks fed a deliberately wrong input must fail.
add_test(NAME test_capture_negative COMMAND test_capture ${CMAKE_CURRENT_BINARY_DIR} --corrupt)
add_test(NAME test_focus_negative COMMAND test_focus ${CMAKE_CURRENT_BINARY_DIR} --swap)
set_tests_properties(test_capture_negative test_focus_negative PROPERTIES WILL_FAIL TRUE)

# NN engine (docs/gates/NN.md, G-NN-DET-1): CPU vs independent reference over threads and tiles; --perturb must fail.
add_executable(test_nn test_nn.cpp)
target_link_libraries(test_nn PRIVATE holoscope_static)
add_test(NAME test_nn COMMAND test_nn)
add_test(NAME test_nn_negative COMMAND test_nn --perturb)
set_tests_properties(test_nn_negative PROPERTIES WILL_FAIL TRUE)

# Depth from focus: reversed focus distances must fail the depth check.
add_test(NAME test_topo_dff_negative COMMAND test_topo_dff --swap)
set_tests_properties(test_topo_dff_negative PROPERTIES WILL_FAIL TRUE)
