find_package(NeMoSpeech 0.3.1 EXACT CONFIG REQUIRED COMPONENTS ASR)

gufo_extension_target(
  NAME gufo_call_diarization
  SOURCES src/runner.cpp src/provider.cpp
  LINK_LIBRARIES gufo_ext_runtime gufo_ext_core NeMoSpeech::ASR Threads::Threads
)

gufo_extension_target(
  NAME nemotron_transcribe_runner_test
  SOURCES src/runner.cpp tests/fake_sdk.cpp tests/runner_test.cpp
  LINK_LIBRARIES gufo_ext_runtime gufo_ext_core Threads::Threads
)
if(TARGET nemotron_transcribe_runner_test)
  get_target_property(_nemo_public_headers NeMoSpeech::ASR INTERFACE_INCLUDE_DIRECTORIES)
  target_include_directories(nemotron_transcribe_runner_test PRIVATE ${_nemo_public_headers})
  add_test(NAME nemotron_transcribe.runner COMMAND nemotron_transcribe_runner_test)
  set_tests_properties(nemotron_transcribe.runner PROPERTIES LABELS "nemotron-transcribe;cpu")
endif()

# Native Microsoft decoder, dual audio encoders and optional exact-target draft.
# Provider/model installation and task-quality status are tracked separately.
gufo_extension_target(
  NAME gufo_call_diarization_vibevoice_hip
  SOURCES
    src/vibevoice/model_files.cpp
    src/vibevoice/dflash_model.cpp
    src/vibevoice/tokenizer.cpp
    src/vibevoice/transcript.cpp
    src/vibevoice/runner.cpp
    src/vibevoice/provider.cpp
    src/vibevoice/streaming_model.cpp
    src/vibevoice/streaming_session.cpp
    src/vibevoice/streaming_resampler.cpp
    src/vibevoice/streaming_runner.cpp
    src/vibevoice/streaming_provider.cpp
    src/vibevoice/hip/audio_encoder.cpp
    src/vibevoice/hip/text_decoder.cpp
    src/vibevoice/hip/dflash.cpp
    src/vibevoice/hip/blas.cpp
  LINK_LIBRARIES
    gufo_ext_runtime gufo_ext_core gufo_ext_hip gufo::qwen_family
    hip::host roc::hipblas roc::hipblaslt
)
if(TARGET gufo_call_diarization_vibevoice_hip)
  find_package(PkgConfig REQUIRED)
  pkg_check_modules(VIBEVOICE_AOTRITON REQUIRED IMPORTED_TARGET granite-aotriton)
  target_link_libraries(gufo_call_diarization_vibevoice_hip PRIVATE PkgConfig::VIBEVOICE_AOTRITON)
  target_compile_definitions(gufo_call_diarization_vibevoice_hip PRIVATE ENGINE_ENABLE_HIP=1)
  target_include_directories(gufo_call_diarization_vibevoice_hip PRIVATE "${GUFO_EXTENSION_BUILD_ROOT}/src")
  set_target_properties(gufo_call_diarization_vibevoice_hip PROPERTIES HIP_STANDARD 20 HIP_STANDARD_REQUIRED YES)
  gufo_extension_hip_sources(gufo_call_diarization_vibevoice_hip
    SOURCES src/vibevoice/hip/audio_ops.hip src/vibevoice/hip/text_ops.hip
      src/vibevoice/hip/aot_attention.hip src/vibevoice/hip/dflash_ops.hip)
endif()

gufo_extension_target(
  NAME vibevoice_dflash_test
  SOURCES tests/vibevoice/dflash_test.cpp src/vibevoice/dflash_model.cpp
    src/vibevoice/model_files.cpp
  LINK_LIBRARIES gufo_ext_runtime gufo_ext_core
)
if(TARGET vibevoice_dflash_test)
  add_test(NAME call_diarization.vibevoice_dflash COMMAND vibevoice_dflash_test)
  set_tests_properties(call_diarization.vibevoice_dflash PROPERTIES
    LABELS "call-diarization;vibevoice;cpu;speculation")
endif()

foreach(_vibevoice_probe IN ITEMS attention_modes dflash_runtime)
  gufo_extension_target(
    NAME vibevoice_${_vibevoice_probe}_test
    SOURCES tests/vibevoice/${_vibevoice_probe}_test.cpp
    LINK_LIBRARIES gufo_call_diarization_vibevoice_hip
      gufo_ext_runtime gufo_ext_core gufo_ext_hip gufo::qwen_family
      hip::host roc::hipblas roc::hipblaslt
  )
  if(TARGET vibevoice_${_vibevoice_probe}_test)
    target_compile_definitions(vibevoice_${_vibevoice_probe}_test PRIVATE ENGINE_ENABLE_HIP=1)
    if(_vibevoice_probe STREQUAL "attention_modes")
      # Its analytical reference uses HIP's BF16 conversion operators, which
      # are available under the HIP compiler rather than the host GNU facade.
      set_source_files_properties(
        "${GUFO_EXTENSION_BUILD_ROOT}/tests/vibevoice/attention_modes_test.cpp"
        PROPERTIES LANGUAGE HIP)
      set_target_properties(vibevoice_attention_modes_test PROPERTIES
        HIP_STANDARD 20 HIP_STANDARD_REQUIRED YES)
    endif()
    install(TARGETS vibevoice_${_vibevoice_probe}_test
      RUNTIME DESTINATION libexec/call-diarization)
  endif()
endforeach()

gufo_extension_target(
  NAME vibevoice_streaming_test
  SOURCES
    tests/vibevoice/streaming_test.cpp src/vibevoice/model_files.cpp
    src/vibevoice/streaming_model.cpp src/vibevoice/streaming_session.cpp
    src/vibevoice/streaming_resampler.cpp
  LINK_LIBRARIES gufo_ext_runtime gufo_ext_core
)
if(TARGET vibevoice_streaming_test)
  add_test(NAME call_diarization.vibevoice_streaming COMMAND vibevoice_streaming_test
    "${GUFO_EXTENSION_BUILD_ROOT}/tests/vibevoice/fixtures/streaming-config.json"
    "${GUFO_EXTENSION_BUILD_ROOT}/tests/vibevoice/fixtures/streaming-processor.json")
  set_tests_properties(call_diarization.vibevoice_streaming PROPERTIES
    LABELS "call-diarization;vibevoice;cpu;streaming")
endif()

gufo_extension_target(
  NAME vibevoice_contract_test
  SOURCES tests/vibevoice/contract_test.cpp src/vibevoice/model_files.cpp src/vibevoice/transcript.cpp
  LINK_LIBRARIES gufo_ext_runtime gufo_ext_core
)
if(TARGET vibevoice_contract_test)
  add_test(NAME call_diarization.vibevoice_contract COMMAND vibevoice_contract_test
    "${GUFO_EXTENSION_BUILD_ROOT}/tests/vibevoice/fixtures/config.json")
  set_tests_properties(call_diarization.vibevoice_contract PROPERTIES LABELS "call-diarization;vibevoice;cpu")
endif()

gufo_extension_target(
  NAME vibevoice_model_files_test
  SOURCES tests/vibevoice/model_files_test.cpp src/vibevoice/model_files.cpp
  LINK_LIBRARIES gufo_ext_runtime gufo_ext_core
)
if(TARGET vibevoice_model_files_test)
  add_test(NAME call_diarization.vibevoice_model_files COMMAND vibevoice_model_files_test)
  set_tests_properties(call_diarization.vibevoice_model_files PROPERTIES
    LABELS "call-diarization;vibevoice;cpu")
endif()

gufo_extension_target(
  NAME vibevoice_tokenizer_test
  SOURCES tests/vibevoice/tokenizer_test.cpp src/vibevoice/model_files.cpp src/vibevoice/tokenizer.cpp
  LINK_LIBRARIES gufo_ext_runtime gufo_ext_core gufo::qwen_family
)
if(TARGET vibevoice_tokenizer_test)
  add_test(NAME call_diarization.vibevoice_tokenizer COMMAND vibevoice_tokenizer_test
    --from-env "${GUFO_EXTENSION_BUILD_ROOT}/tests/vibevoice/fixtures/prompts.json")
  set_tests_properties(call_diarization.vibevoice_tokenizer PROPERTIES
    LABELS "call-diarization;vibevoice;cpu;tokenizer" SKIP_RETURN_CODE 77)
endif()

gufo_extension_target(
  NAME vibevoice_component_trace
  SOURCES tests/vibevoice/component_trace.cpp
  LINK_LIBRARIES
    gufo_call_diarization_vibevoice_hip gufo_ext_runtime gufo_ext_core gufo_ext_hip
    gufo::qwen_family hip::host roc::hipblas roc::hipblaslt
)
if(TARGET vibevoice_component_trace)
  target_compile_definitions(vibevoice_component_trace PRIVATE ENGINE_ENABLE_HIP=1)
  install(TARGETS vibevoice_component_trace RUNTIME DESTINATION libexec/call-diarization)
endif()

gufo_extension_target(
  NAME vibevoice_streaming_trace
  SOURCES tests/vibevoice/streaming_trace.cpp
  LINK_LIBRARIES
    gufo_call_diarization_vibevoice_hip gufo_ext_runtime gufo_ext_core gufo_ext_hip
    gufo::qwen_family hip::host roc::hipblas roc::hipblaslt
)
if(TARGET vibevoice_streaming_trace)
  target_compile_definitions(vibevoice_streaming_trace PRIVATE ENGINE_ENABLE_HIP=1)
  install(TARGETS vibevoice_streaming_trace RUNTIME DESTINATION libexec/call-diarization)
endif()
