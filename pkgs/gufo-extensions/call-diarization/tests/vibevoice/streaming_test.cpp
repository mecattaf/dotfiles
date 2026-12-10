#include "../../src/vibevoice/streaming_session.hpp"

#include <cmath>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <stdexcept>

namespace vv = gufo::models::vibevoice;
namespace {
void Require(bool ok, const char* message) {
  if (!ok) throw std::runtime_error(message);
}
struct State {
  int begins{}, calls{};
  bool throw_second{};
  std::vector<std::vector<float>> windows;
  std::vector<std::uint64_t> offsets;
  std::vector<std::size_t> caps;
};
class Backend final : public vv::StreamingBackend {
public:
  explicit Backend(std::shared_ptr<State> state) : state_(std::move(state)) {}
  void Begin(std::string_view, const gufo::ext::CancellationCheck&) override { ++state_->begins; }
  vv::StreamingChunkOutput Step(std::span<const float> window, std::uint64_t offset,
                                 std::size_t cap, const gufo::ext::CancellationCheck& cancel) override {
    Require(!cancel || !cancel(), "cancelled work reached fake backend");
    ++state_->calls;
    if (state_->throw_second && state_->calls == 2)
      throw std::runtime_error("injected native failure");
    state_->windows.emplace_back(window.begin(), window.end());
    state_->offsets.push_back(offset);
    state_->caps.push_back(cap);
    vv::StreamingChunkOutput output;
    output.text = state_->calls == 1 ? "unattributed Speak" : "er 2: hello Speaker 3: yes";
    output.raw_text = output.text;
    output.ids.assign(std::min<std::size_t>(2, cap), 100 + state_->calls);
    output.incomplete = cap < 2;
    return output;
  }
private:
  std::shared_ptr<State> state_;
};
std::unique_ptr<vv::StreamingBackend> Make(const std::shared_ptr<State>& state) {
  return std::make_unique<Backend>(state);
}
void Rejects(auto&& operation, const char* message) {
  bool rejected = false;
  try { operation(); } catch (const std::exception&) { rejected = true; }
  Require(rejected, message);
}
}  // namespace
int main(int argc, char** argv) {
  try {
    constexpr auto chunk = vv::kStreamingFrames * vv::kHop;
    constexpr auto lookahead = vv::kStreamingLookaheadFrames * vv::kHop;
    auto state = std::make_shared<State>();
    vv::StreamingSession session(Make(state), 24000);
    std::string error, delivered;
    auto callback = [&](std::string_view delta) { delivered += delta; return true; };
    std::vector<float> audio(chunk * 2, .25f);
    audio.front() = 2.0f;  // normalize_audio=false: peak protection is not inserted.
    audio[chunk] = -.75f;
    Require(session.Push(std::span(audio).first(chunk), callback, &error) && state->calls == 0,
            "decoded without required lookahead");
    Require(session.Push(std::span(audio).subspan(chunk, lookahead), callback, &error) && state->calls == 1,
            "complete first window did not produce live output");
    Require(session.Push(std::span(audio).subspan(chunk + lookahead), callback, &error) && state->calls == 1,
            "partial second lookahead was decoded prematurely");
    Require(session.Finish(callback, &error) && state->calls == 2 && state->begins == 1,
            "Finish did not flush second chunk against the same session");
    Require(state->windows[0].size() == chunk + lookahead && state->windows[0].front() == 2.0f &&
            state->windows[0][chunk] == -.75f && state->windows[1].front() == -.75f &&
            state->windows[1][chunk] == 0,
            "lookahead overlap, original amplitude or zero-padded tail changed");
    Require(state->offsets == std::vector<std::uint64_t>{0, 1665},
            "per-chunk sigma/latent noise counter restarted or reused");
    Require(session.audio_samples() == audio.size() && session.chunks().size() == 2 &&
            session.chunks()[0].end == session.chunks()[1].start &&
            session.chunks()[1].end == static_cast<double>(audio.size()) / 24000 &&
            delivered == session.text() && session.raw_text() == session.text(),
            "chunk-bound times, raw evidence or incremental text changed");
    const auto segments = session.segments();
    Require(segments.size() == 3 && !segments[0].speaker && segments[0].text == "unattributed" &&
            segments[1].speaker == "speaker:2" && segments[1].text == "hello" &&
            segments[2].speaker == "speaker:3" && segments[2].text == "yes" &&
            segments[1].start == segments[2].start && segments[1].end == segments[2].end,
            "split native speaker tags, unknown text or coarse simultaneous bounds lost");
    Require(session.Finish(callback, &error) && state->calls == 2,
            "idempotent Finish decoded duplicate audio");
    Require(!session.Push({}, callback, &error), "Push after Finish accepted");

    auto stopped = std::make_shared<State>();
    vv::StreamingSession cancelled(Make(stopped), 24000);
    std::vector<float> large(chunk * 3, .1f);
    Require(!cancelled.Push(large, [](auto) { return false; }, &error) && stopped->calls == 1 &&
            !cancelled.Push({}, {}, &error) && !cancelled.Finish({}, &error) && stopped->calls == 1,
            "consumer cancellation did not stop subsequent native chunks");
    auto failed = std::make_shared<State>();
    failed->throw_second = true;
    vv::StreamingSession failure(Make(failed), 24000);
    Require(!failure.Push(large, {}, &error) && failure.incomplete() && failure.chunks().size() == 1 &&
            failure.raw_text() == "unattributed Speak" && !failure.Finish({}, &error),
            "native failure discarded prior evidence or retried a failed session");
    auto limited = std::make_shared<State>();
    vv::StreamingSession budget(Make(limited), 24000, {}, 3);
    Require(budget.Push(large, {}, &error) && budget.Finish({}, &error) && budget.incomplete() &&
            limited->caps == std::vector<std::size_t>{3, 1} && budget.output_tokens() == 3 &&
            budget.chunks().size() == 2,
            "total request budget was reset per audio chunk or exhaustion hidden");
    auto invalid = std::make_shared<State>();
    vv::StreamingSession nonfinite(Make(invalid), 24000);
    float nan = std::numeric_limits<float>::quiet_NaN();
    Require(!nonfinite.Push(std::span(&nan, 1), {}, &error) && invalid->calls == 0,
            "nonfinite audio reached inference");

    std::vector<float> input(90000);
    for (std::size_t i = 0; i < input.size(); ++i) input[i] = std::sin(i * .03f);
    vv::StreamingResampler all(16000, 24000), split(16000, 24000);
    std::vector<float> a, b;
    all.Push(input, &a); all.Finish(&a);
    for (std::size_t i = 0; i < input.size(); i += 701)
      split.Push(std::span(input).subspan(i, std::min<std::size_t>(701, input.size() - i)), &b);
    split.Finish(&b);
    Require(a == b && a.size() == 135000, "streaming resampling depends on network packet splits");

    Require(vv::StreamingTensorName("language_model.model.layers.1.self_attn.q_proj.weight") ==
                "model.language_model.layers.1.self_attn.q_proj.weight" &&
            vv::StreamingTensorName("acoustic_tokenizer_encoder.stem.conv.conv.weight") ==
                "model.acoustic_tokenizer.encoder.downsample_layers.0.0.conv.conv.weight" &&
            vv::StreamingTensorName("semantic_tokenizer_encoder.conv_layers.5.stage.7.mixer.conv.weight") ==
                "model.semantic_tokenizer.encoder.stages.6.7.mixer.conv.conv.conv.weight" &&
            vv::StreamingTensorName("multi_modal_projector.acoustic_linear_1.bias") ==
                "model.acoustic_connector.fc1.bias",
            "checkpoint tensor aliases changed");
    Rejects([] { vv::StreamingTensorName("acoustic_tokenizer_encoder.conv_layers.6.conv.conv.weight"); },
            "unknown encoder profile silently aliased");
    Require(vv::StreamingPrompt({}).ends_with("speaker, content\n"), "native streaming prompt changed");
    if (argc == 3) {
      auto config = vv::ReadJson(argv[1]);
      vv::ValidateStreamingConfig(config);
      auto processor = vv::ReadJson(argv[2]);
      vv::ValidateStreamingProcessor(processor);
      processor["normalize_audio"] = true;
      Rejects([&] { vv::ValidateStreamingProcessor(processor); }, "streaming normalization drift accepted");
      config["acoustic_tokenizer_config"]["fix_std"] = 0.625;
      Rejects([&] { vv::ValidateStreamingConfig(config); }, "different old noise distribution accepted");
    }
    if (const auto* path = std::getenv("VIBEVOICE_STREAMING_MODEL")) {
      // Public checkpoint metadata only: bind every requested tensor shape
      // and alias without copying weights or initializing a GPU.
      vv::ModelFiles files(path, &vv::ValidateStreamingConfig, &vv::StreamingTensorName);
      const auto need = [&](const std::string& name, std::vector<std::uint64_t> shape) {
        const auto tensor = files.Find(name);
        Require(tensor.shape == shape && tensor.dtype == gufo::safetensors::Dtype::kBF16,
                "actual streaming checkpoint tensor alias/shape/dtype mismatch");
      };
      for (std::size_t layer = 0; layer < 28; ++layer) {
        const auto p = "language_model.model.layers." + std::to_string(layer) + ".";
        need(p + "input_layernorm.weight", {3584});
        need(p + "post_attention_layernorm.weight", {3584});
        for (const auto& [projection, out] : std::vector<std::pair<std::string, std::uint64_t>>{
                 {"q_proj", 3584}, {"k_proj", 512}, {"v_proj", 512}}) {
          need(p + "self_attn." + projection + ".weight", {out, 3584});
          need(p + "self_attn." + projection + ".bias", {out});
        }
        need(p + "self_attn.o_proj.weight", {3584, 3584});
        need(p + "mlp.gate_proj.weight", {18944, 3584});
        need(p + "mlp.up_proj.weight", {18944, 3584});
        need(p + "mlp.down_proj.weight", {3584, 18944});
      }
      need("language_model.model.embed_tokens.weight", {152064, 3584});
      need("language_model.model.norm.weight", {3584});
      need("language_model.lm_head.weight", {152064, 3584});
      const std::size_t depths[]{3, 3, 3, 3, 3, 3, 8}, ratios[]{2, 2, 4, 5, 5, 8};
      for (const std::string type : {"acoustic", "semantic"}) {
        const auto root = type + "_tokenizer_encoder.";
        need(root + "stem.conv.conv.weight", {32, 1, 7});
        need(root + "stem.conv.conv.bias", {32});
        std::uint64_t width = 32;
        for (std::size_t stage = 0; stage < 7; ++stage) {
          if (stage) {
            const auto p = root + "conv_layers." + std::to_string(stage - 1) + ".conv.conv.";
            need(p + "weight", {2 * width, width, ratios[stage - 1] * 2});
            need(p + "bias", {2 * width});
            width *= 2;
          }
          for (std::size_t block = 0; block < depths[stage]; ++block) {
            const auto p = root + (stage ? "conv_layers." + std::to_string(stage - 1) + ".stage."
                                         : std::string("stem.stage.")) + std::to_string(block) + ".";
            for (const auto* vector : {"norm.weight", "ffn_norm.weight", "gamma", "ffn_gamma", "mixer.conv.bias"})
              need(p + vector, {width});
            need(p + "mixer.conv.weight", {width, 1, 7});
            need(p + "ffn.linear1.weight", {width * 4, width});
            need(p + "ffn.linear1.bias", {width * 4});
            need(p + "ffn.linear2.weight", {width, width * 4});
            need(p + "ffn.linear2.bias", {width});
          }
        }
        const std::uint64_t latent = type == "acoustic" ? 64 : 128;
        need(root + "head.conv.weight", {latent, width, 7});
        need(root + "head.conv.bias", {latent});
        const auto p = "multi_modal_projector." + type;
        need(p + "_linear_1.weight", {3584, latent});
        need(p + "_linear_1.bias", {3584});
        need(p + "_norm.weight", {3584});
        need(p + "_linear_2.weight", {3584, 3584});
        need(p + "_linear_2.bias", {3584});
      }
    }
    std::cout << "streaming native contract: two chunks, overlap/tail, persistent state/noise, "
                 "speaker/unknown evidence, resampling, budgets and cancellation passed\n";
    return 0;
  } catch (const std::exception& failure) {
    std::cerr << failure.what() << '\n';
    return 1;
  }
}
