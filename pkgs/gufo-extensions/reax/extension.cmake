# Native Gufo decision extension. No model bytes or downloads in this build.
gufo_extension_target(
  NAME gufo_reax
  SOURCES src/core.cpp src/json_python.cpp src/profile.cpp src/release_layout.cpp
    src/extension.cpp
    src/common/q8_quantize.cpp src/common/safetensors_files.cpp
  LINK_LIBRARIES gufo_ext_runtime gufo_ext_core
)
if(TARGET gufo_reax)
  target_include_directories(gufo_reax PUBLIC "${GUFO_EXTENSION_BUILD_ROOT}/src")
  if(ENGINE_ENABLE_HIP)
    target_compile_definitions(gufo_reax PRIVATE ENGINE_ENABLE_HIP=1)
  endif()
endif()

gufo_extension_target(
  NAME gufo_reax_d3
  SOURCES src/d3/artifact.cpp src/d3/protocol.cpp
    src/d3/source.cpp src/d3/source_safetensors.cpp
  LINK_LIBRARIES gufo_reax gufo::qwen_family gufo_ext_core gufo_ext_runtime
)
gufo_extension_target(
  NAME gufo_reax_d3_hip
  SOURCES src/d3/member.cpp
  LINK_LIBRARIES gufo_reax_d3 gufo::qwen_family gufo_ext_hip gufo_ext_runtime hip::host
)
gufo_extension_hip_sources(gufo_reax_d3_hip
  SOURCES src/d3/engine.hip src/d3/half.hip
  OPTIONS -fno-fast-math -ffp-contract=off)

gufo_extension_target(
  NAME gufo_reax_gemma
  SOURCES
    src/gemma/decision_contract.cpp src/gemma/protocol.cpp
    src/gemma/donor/config.cpp src/gemma/donor/weights.cpp
    src/gemma/donor/tokenizer.cpp src/gemma/donor/draft_vocab.cpp
    src/gemma/source.cpp src/gemma/source_safetensors.cpp
    src/gemma/tokenizer_json.cpp
  LINK_LIBRARIES gufo_reax gufo_ext_runtime gufo_ext_core
)
if(TARGET gufo_reax_gemma)
  target_include_directories(gufo_reax_gemma PUBLIC
    "${GUFO_EXTENSION_BUILD_ROOT}/src/gemma"
    "${GUFO_EXTENSION_BUILD_ROOT}/src/gemma/donor")
endif()
gufo_extension_target(
  NAME gufo_reax_gemma_hip
  SOURCES src/gemma/engine.cpp src/gemma/member.cpp
    src/gemma/donor/hip/device_model.cpp src/gemma/donor/hip/executor.cpp
  LINK_LIBRARIES gufo_reax_gemma gufo_ext_runtime gufo_ext_core
    gufo_ext_cache gufo_ext_hip roc::hipblas hip::host Threads::Threads
)
set(_reax_gemma_hip_options -O3 -ffast-math -fno-finite-math-only
  -Wno-unused-command-line-argument)
gufo_extension_hip_sources(gufo_reax_gemma_hip
  SOURCES src/gemma/donor/hip/candidates.hip.cpp
    src/gemma/donor/hip/kernels.hip.cpp
    src/gemma/donor/hip/moe_prefill.hip.cpp
    src/gemma/donor/hip/half_gemm.hip.cpp
    src/gemma/donor/hip/nvfp4_gemm.hip.cpp
  OPTIONS ${_reax_gemma_hip_options})
# Keep the donor's strict semantics for attention and projection boundaries.
gufo_extension_hip_sources(gufo_reax_gemma_hip
  SOURCES src/gemma/donor/hip/attention_wmma.hip.cpp
    src/gemma/donor/hip/gemv.hip.cpp src/gemma/donor/hip/moe.hip.cpp
    src/gemma/donor/hip/wmma_gemv.hip.cpp
  OPTIONS ${_reax_gemma_hip_options} -fno-fast-math -ffp-contract=off)
gufo_extension_hip_sources(gufo_reax_gemma_hip
  SOURCES src/gemma/donor/hip/ggml/argmax.hip.cpp
    src/gemma/donor/hip/ggml/gemv.hip.cpp
    src/gemma/donor/hip/ggml/gemv_quant.hip.cpp
    src/gemma/donor/hip/ggml/prefill_embed.hip.cpp)
gufo_extension_hip_sources(gufo_reax_gemma_hip
  SOURCES src/gemma/donor/hip/ggml/prefill_quant_gemm.hip.cpp
  OPTIONS -fno-slp-vectorize)
gufo_extension_hip_sources(gufo_reax_gemma_hip
  SOURCES src/gemma/donor/hip/ggml/prefill_quant_wave64.hip.cpp
  OPTIONS -mwavefrontsize64 -fno-slp-vectorize)

gufo_extension_target(
  NAME gufo_reax_hip
  SOURCES src/provider.cpp src/pass_arena.cpp
  LINK_LIBRARIES gufo_reax gufo_reax_d3_hip gufo_reax_gemma_hip gufo_ext_runtime
    gufo_ext_hip hip::host
)
# The SDK makes implementation links private. Each source target names its
# own package include directory rather than relying on transitive includes.
foreach(_reax_target gufo_reax_d3 gufo_reax_d3_hip gufo_reax_gemma
                     gufo_reax_gemma_hip gufo_reax_hip)
  if(TARGET ${_reax_target})
    target_include_directories(${_reax_target} PRIVATE
      "${GUFO_EXTENSION_BUILD_ROOT}/src")
  endif()
endforeach()
# The provider opens the members' weight sources (gemma/source.hpp reads the
# donor's weight and tokenizer headers).
if(TARGET gufo_reax_hip)
  target_include_directories(gufo_reax_hip PRIVATE
    "${GUFO_EXTENSION_BUILD_ROOT}/src/gemma"
    "${GUFO_EXTENSION_BUILD_ROOT}/src/gemma/donor")
endif()
# The REAX development tree adds cmake/dev.cmake (diagnostic profiles, layer
# traces, a Nix compile pool); the released extension has none of it.
include("${GUFO_EXTENSION_BUILD_ROOT}/cmake/dev.cmake" OPTIONAL)
include("${GUFO_EXTENSION_BUILD_ROOT}/cmake/reax_tests.cmake")
install(FILES "${GUFO_EXTENSION_BUILD_ROOT}/LICENSE"
  "${GUFO_EXTENSION_BUILD_ROOT}/NOTICE"
  DESTINATION share/licenses/gufo/extensions/reax)
install(DIRECTORY "${GUFO_EXTENSION_BUILD_ROOT}/LICENSES/"
  DESTINATION share/licenses/gufo/extensions/reax/third-party)
