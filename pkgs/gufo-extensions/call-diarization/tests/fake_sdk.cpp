#include "fake_sdk.hpp"
#include <nemo_speech/asr.h>
#include <nemo_speech/diar.h>
#include <algorithm>
#include <limits>

struct nemo_speech_asr_recognizer {};
struct nemo_speech_asr_result {};
namespace fake_sdk { State state; }

extern "C" {
uint32_t nemo_speech_asr_sdk_abi_version() { return fake_sdk::state.abi_version; }
nemo_speech_asr_recognition_options nemo_speech_asr_recognition_options_default() {
  ++fake_sdk::state.default_factory_calls;
  nemo_speech_asr_recognition_options value{};
  value.size = sizeof(value);
  return value;
}
nemo_speech_asr_salm_config nemo_speech_asr_salm_config_default() {
  ++fake_sdk::state.default_factory_calls;
  nemo_speech_asr_salm_config value{};
  value.size = sizeof(value);
  return value;
}
nemo_speech_asr_status nemo_speech_asr_create(const nemo_speech_asr_recognizer_config* cfg,
                                             nemo_speech_asr_recognizer** out) {
  fake_sdk::state.context = cfg->salm->max_context;
  fake_sdk::state.strict = cfg->salm->require_gpu_compute && cfg->backend->gpu == 0 &&
                           cfg->salm->n_cpu_moe == 0 && cfg->salm->mtp_draft == 0 &&
                           cfg->salm->batched == 0 && cfg->salm->max_sequences == 1;
  *out = new nemo_speech_asr_recognizer;
  return NEMO_SPEECH_ASR_OK;
}
void nemo_speech_asr_destroy(nemo_speech_asr_recognizer* value) { delete value; }
void nemo_speech_asr_result_destroy(nemo_speech_asr_result* value) { delete value; }
nemo_speech_asr_status nemo_speech_asr_recognize_f32(
    nemo_speech_asr_recognizer*, const nemo_speech_asr_recognition_options* opts,
    const float*, size_t, int32_t, nemo_speech_asr_result** out) {
  ++fake_sdk::state.calls;
  fake_sdk::state.output_cap = opts->max_output_tokens;
  fake_sdk::state.language = opts->language_code ? opts->language_code : "";
  fake_sdk::state.instructions = opts->instructions ? opts->instructions : "";
  if (opts->is_cancelled && opts->is_cancelled(opts->cancel_user_data))
    return NEMO_SPEECH_ASR_ERROR_CANCELLED;
  if (opts->on_text && !opts->on_text(opts->text_user_data, "<sp", 3))
    return NEMO_SPEECH_ASR_ERROR_CANCELLED;
  if (opts->on_text && !opts->on_text(opts->text_user_data, "k:1>one ", 8))
    return NEMO_SPEECH_ASR_ERROR_CANCELLED;
  if (opts->on_text && !opts->on_text(opts->text_user_data, "<spk:0>two", 10))
    return NEMO_SPEECH_ASR_ERROR_CANCELLED;
  *out = new nemo_speech_asr_result;
  return NEMO_SPEECH_ASR_OK;
}
bool nemo_speech_asr_result_has_salm(const nemo_speech_asr_result*) { return true; }
const char* nemo_speech_asr_result_salm_encoder_backend(const nemo_speech_asr_result*) { return "Vulkan0"; }
const char* nemo_speech_asr_result_salm_decoder_backend(const nemo_speech_asr_result*) { return "Vulkan"; }
const char* nemo_speech_asr_result_salm_encoder_device(const nemo_speech_asr_result*) { return "test GPU"; }
const char* nemo_speech_asr_result_salm_decoder_device(const nemo_speech_asr_result*) { return "test GPU"; }
bool nemo_speech_asr_result_salm_encoder_gpu_verified(const nemo_speech_asr_result*) { return fake_sdk::state.verified; }
bool nemo_speech_asr_result_salm_decoder_gpu_verified(const nemo_speech_asr_result*) { return fake_sdk::state.verified; }
const char* nemo_speech_asr_result_transcript(const nemo_speech_asr_result*, size_t) { return "one two three"; }
const char* nemo_speech_asr_result_salm_text(const nemo_speech_asr_result*) { return "<spk:1>one <spk:0>two three"; }
const char* nemo_speech_asr_result_language_code(const nemo_speech_asr_result*, size_t, size_t) { return "en"; }
int32_t nemo_speech_asr_result_salm_audio_tokens(const nemo_speech_asr_result*) { return 13; }
int32_t nemo_speech_asr_result_salm_prompt_tokens(const nemo_speech_asr_result*) { return 141; }
int32_t nemo_speech_asr_result_salm_completion_tokens(const nemo_speech_asr_result*) { return 7; }
bool nemo_speech_asr_result_salm_generation_complete(const nemo_speech_asr_result*) { return fake_sdk::state.generation_complete; }
int32_t nemo_speech_asr_result_salm_unaligned_words(const nemo_speech_asr_result*) { return fake_sdk::state.unaligned_words; }
const char* nemo_speech_asr_result_salm_alignment_status(const nemo_speech_asr_result*) { return "aligned"; }
const char* nemo_speech_asr_result_salm_failure_reason(const nemo_speech_asr_result*) { return ""; }
size_t nemo_speech_asr_result_salm_segment_count(const nemo_speech_asr_result*) {
  return fake_sdk::state.no_activity ? 0 : 2;
}
int64_t nemo_speech_asr_result_salm_activity_frames(const nemo_speech_asr_result*) {
  return fake_sdk::state.no_activity ? 0 : fake_sdk::state.posterior_frames;
}
int32_t nemo_speech_asr_result_salm_activity_speakers(const nemo_speech_asr_result*) {
  return fake_sdk::state.posterior_speakers;
}
double nemo_speech_asr_result_salm_activity_frame_seconds(const nemo_speech_asr_result*) {
  return fake_sdk::state.posterior_period;
}
nemo_speech_asr_status nemo_speech_asr_result_salm_activity_probs(
    const nemo_speech_asr_result*, float* out, size_t capacity) {
  ++fake_sdk::state.activity_calls;
  if (fake_sdk::state.probabilities_fail || capacity != 800 || out == nullptr)
    return NEMO_SPEECH_ASR_ERROR_INVALID_ARGUMENT;
  std::fill_n(out, capacity, .9f);
  if (fake_sdk::state.invalid_probability)
    out[0] = std::numeric_limits<float>::quiet_NaN();
  return NEMO_SPEECH_ASR_OK;
}
nemo_speech_asr_status nemo_speech_diar_postprocess_f32(
    const float* probabilities, size_t values, int64_t frames, int32_t speakers, double period,
    const nemo_speech_diar_segmentation_config* cfg,
    nemo_speech_diar_segment* out, size_t capacity, size_t* count) {
  ++fake_sdk::state.postprocess_calls;
  if (fake_sdk::state.postprocess_fail || !count || cfg != nullptr || !probabilities ||
      probabilities[0] != .9f || values != 800 || frames != 100 || speakers != 8 || period != .01)
    return NEMO_SPEECH_ASR_ERROR_INVALID_ARGUMENT;
  *count = fake_sdk::state.postprocess_oversize ? 801 : 2;
  if (!out)
    return NEMO_SPEECH_ASR_OK;
  if (capacity < 2)
    return NEMO_SPEECH_ASR_ERROR_INVALID_ARGUMENT;
  if (fake_sdk::state.postprocess_grow) {
    *count = capacity + 1;
    return NEMO_SPEECH_ASR_OK;
  }
  out[0] = {0, .65, 1};
  out[1] = {.1, fake_sdk::state.postprocess_invalid_bounds ? 2 : 1.079,
            fake_sdk::state.postprocess_invalid_slot ? 9 : 2};
  return NEMO_SPEECH_ASR_OK;
}
bool nemo_speech_asr_result_salm_segment_at(const nemo_speech_asr_result*, size_t i,
                                           nemo_speech_asr_salm_segment* out) {
  if (i > 1) return false;
  out->start = i ? .1 : 0;
  out->end = fake_sdk::state.invalid_bounds ? 2 : (i ? .7 : .5);
  out->speaker_slot = static_cast<int>(i);
  return true;
}
size_t nemo_speech_asr_result_salm_word_count(const nemo_speech_asr_result*) { return 3; }
bool nemo_speech_asr_result_salm_word_at(const nemo_speech_asr_result*, size_t i,
                                        nemo_speech_asr_salm_word* out) {
  if (i > 2) return false;
  out->start = i == 2 ? .8 : (i ? .1 : 0);
  out->end = i == 2 ? .9 : (i ? .3 : .2);
  out->speaker_slot = i == 2 ? -1 : static_cast<int>(i);
  out->inline_speaker = i ? 0 : 1;
  out->text = i == 2 ? "three" : (i ? "two" : "one");
  return true;
}
const char* nemo_speech_asr_last_error() { return "fake failure"; }
}
