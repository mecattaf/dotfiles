# REAX development build: dotfiles tree only. The release export omits this
# file and src/dev, so the released extension builds none of it.
#
# REAX_DEV=ON adds the development decision routes (GGUF ensemble and
# component profiles, REAX_TRACE_DIR layer traces). `gufo extension install`
# passes no -D options to CMake, so the environment variable REAX_DEV=ON
# selects it there as well.
option(REAX_DEV "Build the REAX development routes and diagnostics" OFF)
if(NOT REAX_DEV AND "$ENV{REAX_DEV}" MATCHES "^(1|ON|on|TRUE|true|YES|yes)$")
  set(REAX_DEV ON)
endif()
if(REAX_DEV)
  message(STATUS "REAX: development routes and diagnostics (REAX_DEV=ON)")
  if(TARGET gufo_reax)
    target_sources(gufo_reax PRIVATE
      "${GUFO_EXTENSION_BUILD_ROOT}/src/dev/profiles.cpp"
      "${GUFO_EXTENSION_BUILD_ROOT}/src/dev/probe.cpp"
      "${GUFO_EXTENSION_BUILD_ROOT}/src/dev/trace_env.cpp"
      "${GUFO_EXTENSION_BUILD_ROOT}/src/dev/component_runner.cpp")
    target_compile_definitions(gufo_reax PRIVATE REAX_DEV=1)
  endif()
  if(TARGET gufo_reax_hip)
    target_sources(gufo_reax_hip PRIVATE
      "${GUFO_EXTENSION_BUILD_ROOT}/src/dev/routes.cpp")
    target_compile_definitions(gufo_reax_hip PRIVATE REAX_DEV=1)
  endif()
endif()

# Gufo's module builder lets CMake choose its parallelism. Honor Nix's
# declared build cores through Ninja's native compile pool as well; the
# runCommand module derivation does not have a CMake setup hook.
if(DEFINED ENV{NIX_BUILD_CORES} AND "$ENV{NIX_BUILD_CORES}" MATCHES "^[1-9][0-9]*$")
  set_property(GLOBAL APPEND PROPERTY JOB_POOLS
    "reax_compile=$ENV{NIX_BUILD_CORES}")
  foreach(_reax_target gufo_reax gufo_reax_d3 gufo_reax_d3_hip gufo_reax_gemma
                       gufo_reax_gemma_hip gufo_reax_hip)
    if(TARGET ${_reax_target})
      set_property(TARGET ${_reax_target} PROPERTY JOB_POOL_COMPILE reax_compile)
    endif()
  endforeach()
endif()
