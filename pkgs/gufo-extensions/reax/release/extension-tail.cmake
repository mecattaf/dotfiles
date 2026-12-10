# ROCm imported targets. The Gufo SDK's HIP build finds hip, hipblas and the others
# (find_package); the manifest's `packages` field names only pkg-config modules, so
# the targets REAX links are checked here at configure. A missing one would otherwise
# fail only at generate time with a generic CMake error.
if(TARGET gufo_reax_gemma_hip)
  foreach(_reax_rocm IN ITEMS hip::host roc::hipblas)
    if(NOT TARGET ${_reax_rocm})
      message(FATAL_ERROR "reax: gufo_reax_gemma_hip links ${_reax_rocm}, which this "
        "Gufo SDK did not provide. Install ROCm HIP and hipBLAS and use a Gufo SDK "
        "whose HIP build found them.")
    endif()
  endforeach()
endif()
