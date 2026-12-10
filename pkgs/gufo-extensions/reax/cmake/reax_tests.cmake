# REAX tests: Gufo extension targets with role "test", registered with ctest.
#
#   ctest -L reax -LE gpu        every CPU test (no model files)
#   ctest -L gpu                 the gfx1151 smoke test (needs REAX_TEST_MODEL_ROOT)
#
# Labels: reax;cpu;<area> for CPU tests, reax;gpu;smoke;gfx1151 for the GPU
# test. Tests that read the official REAX-1.4 snapshot take its directory from
# the cache variable REAX_TEST_MODEL_ROOT and exit 77 (ctest: skipped) when it
# is empty; the fixture cases always run.
#
# The test targets exist only when extension.json declares them (the release
# manifest does) and Gufo configures with BUILD_TESTING=ON.
if(NOT DEFINED GUFO_EXTENSION_BUILD_ROOT)
  return()
endif()
get_property(_reax_tests_declared GLOBAL PROPERTY GUFO_EXT_TARGET_reax_core_test_OWNER SET)
if(NOT _reax_tests_declared)
  return()
endif()

set(REAX_TEST_MODEL_ROOT "" CACHE PATH
  "Directory of the official REAX-1.4 snapshot for the tests that read it (empty: they skip)")

# reax_add_test(<ctest name>... TARGET <target> SOURCES <files> LINK <libs>
#               [INCLUDES <dirs>] [ARGS <args>] [LABELS <labels>] [GPU])
# Defines the target once; every name after NAMES is a ctest entry running it.
function(reax_add_test_target target)
  cmake_parse_arguments(ARG "" "" "SOURCES;LINK;INCLUDES" ${ARGN})
  gufo_extension_target(NAME ${target} SOURCES ${ARG_SOURCES} LINK_LIBRARIES ${ARG_LINK})
  if(TARGET ${target})
    target_include_directories(${target} PRIVATE
      "${GUFO_EXTENSION_BUILD_ROOT}/src" ${ARG_INCLUDES})
  endif()
endfunction()

# reax_add_ctest(<name> <target> LABELS <labels> [ARGS <args>] [GPU])
function(reax_add_ctest name target)
  cmake_parse_arguments(ARG "GPU" "" "LABELS;ARGS" ${ARGN})
  if(NOT TARGET ${target})
    return()
  endif()
  add_test(NAME ${name} COMMAND ${target} ${ARG_ARGS})
  set_tests_properties(${name} PROPERTIES LABELS "${ARG_LABELS}" SKIP_RETURN_CODE 77)
  if(ARG_GPU)
    set_tests_properties(${name} PROPERTIES RESOURCE_LOCK gpu TIMEOUT 1800)
  endif()
endfunction()

set(_reax_src "${GUFO_EXTENSION_BUILD_ROOT}/src")
set(_reax_gemma_include "${_reax_src}/gemma" "${_reax_src}/gemma/donor")
set(_reax_scratch "${CMAKE_CURRENT_BINARY_DIR}/reax_test_scratch")
set(_reax_runtime gufo_ext_runtime gufo_ext_core)

# ---- CPU tests -----------------------------------------------------------------

reax_add_test_target(reax_core_test
  SOURCES tests/core_test.cpp
  LINK gufo_reax ${_reax_runtime})
reax_add_ctest(reax.core reax_core_test LABELS "reax;cpu;core" ARGS core)
reax_add_ctest(reax.admission reax_core_test LABELS "reax;cpu;admission" ARGS admission)

set(_reax_profile_args)
if(REAX_TEST_MODEL_ROOT)
  set(_reax_profile_args "${REAX_TEST_MODEL_ROOT}")
endif()
reax_add_test_target(reax_profile_test
  SOURCES tests/profile_test.cpp
  LINK gufo_reax ${_reax_runtime})
reax_add_ctest(reax.profile reax_profile_test LABELS "reax;cpu;profile" ARGS ${_reax_profile_args})

reax_add_test_target(reax_gemma_contract_test
  SOURCES tests/gemma_contract_test.cpp
  LINK gufo_reax_gemma gufo_reax ${_reax_runtime}
  INCLUDES ${_reax_gemma_include})
reax_add_ctest(reax.gemma_contract reax_gemma_contract_test LABELS "reax;cpu;gemma")

reax_add_test_target(reax_gemma_pass_test
  SOURCES tests/gemma_pass_test.cpp
  LINK gufo_reax_gemma gufo_reax ${_reax_runtime}
  INCLUDES ${_reax_gemma_include})
reax_add_ctest(reax.gemma_pass reax_gemma_pass_test LABELS "reax;cpu;gemma;memory")

reax_add_test_target(reax_gemma_prefix_test
  SOURCES tests/gemma_prefix_test.cpp
  LINK gufo_reax_gemma gufo_reax ${_reax_runtime}
  INCLUDES ${_reax_gemma_include})
reax_add_ctest(reax.gemma_prefix reax_gemma_prefix_test LABELS "reax;cpu;gemma;prefix")

reax_add_test_target(reax_d3_pass_test
  SOURCES tests/d3_pass_test.cpp
  LINK gufo_reax_d3 gufo_reax ${_reax_runtime})
reax_add_ctest(reax.d3_pass reax_d3_pass_test LABELS "reax;cpu;d3;memory")

reax_add_test_target(reax_nvfp4_decode_test
  SOURCES tests/nvfp4_decode_test.cpp
  LINK ${_reax_runtime})
reax_add_ctest(reax.nvfp4_decode reax_nvfp4_decode_test LABELS "reax;cpu;nvfp4"
  ARGS --selftest "${_reax_scratch}/nvfp4")

reax_add_test_target(reax_loader_gemma_test
  SOURCES tests/loader_gemma_test.cpp
  LINK gufo_reax_gemma gufo_reax ${_reax_runtime}
  INCLUDES ${_reax_gemma_include})
reax_add_ctest(reax.loader_gemma reax_loader_gemma_test LABELS "reax;cpu;loader" ARGS q8-selftest)
reax_add_ctest(reax.loader_gemma_release reax_loader_gemma_test LABELS "reax;cpu;loader;release"
  ARGS release "${REAX_TEST_MODEL_ROOT}")

set(_reax_d3_args selftest "${_reax_scratch}/loader_d3")
if(REAX_TEST_MODEL_ROOT)
  list(APPEND _reax_d3_args "${REAX_TEST_MODEL_ROOT}/part-d3u")
endif()
reax_add_test_target(reax_loader_d3_test
  SOURCES tests/loader_d3_test.cpp
  LINK gufo_reax_d3 gufo_reax ${_reax_runtime})
reax_add_ctest(reax.loader_d3 reax_loader_d3_test LABELS "reax;cpu;loader" ARGS ${_reax_d3_args})
reax_add_ctest(reax.loader_d3_release reax_loader_d3_test LABELS "reax;cpu;loader;release"
  ARGS release "${REAX_TEST_MODEL_ROOT}")

# ---- GPU test --------------------------------------------------------------------

reax_add_test_target(reax_gpu_smoke_test
  SOURCES tests/gpu/smoke_test.cpp
  LINK gufo_reax_hip gufo_reax ${_reax_runtime} gufo_ext_cache gufo_ext_hip hip::host
  INCLUDES ${_reax_gemma_include})
reax_add_ctest(reax.gpu.smoke reax_gpu_smoke_test GPU LABELS "reax;gpu;smoke;gfx1151"
  ARGS "${REAX_TEST_MODEL_ROOT}")
