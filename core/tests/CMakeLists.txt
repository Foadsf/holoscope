foreach(t test_capture test_focus test_measure test_dng)
  add_executable(${t} ${t}.cpp)
  target_link_libraries(${t} PRIVATE holoscope_static)
  add_test(NAME ${t} COMMAND ${t} ${CMAKE_CURRENT_BINARY_DIR})
endforeach()

# Negative controls: the same checks fed a deliberately wrong input must fail.
add_test(NAME test_capture_negative COMMAND test_capture ${CMAKE_CURRENT_BINARY_DIR} --corrupt)
add_test(NAME test_focus_negative COMMAND test_focus ${CMAKE_CURRENT_BINARY_DIR} --swap)
add_test(NAME test_measure_negative COMMAND test_measure --wrong-orientation)
add_test(NAME test_dng_negative COMMAND test_dng --corrupt)
set_tests_properties(test_capture_negative test_focus_negative test_measure_negative test_dng_negative
                     PROPERTIES WILL_FAIL TRUE)
