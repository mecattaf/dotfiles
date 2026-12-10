find_package(NeMoSpeech 0.3.1 EXACT CONFIG REQUIRED COMPONENTS ASR)

gufo_extension_target(
  NAME gufo_nemotron_transcribe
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
