#include <chrono>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>

#include "../../src/vibevoice/dflash_model.hpp"
#include "../../src/vibevoice/hip/audio_encoder.hpp"
#include "../../src/vibevoice/hip/dflash.hpp"
#include "../../src/vibevoice/hip/text_decoder.hpp"
#include "../../src/vibevoice/model_files.hpp"

namespace v = gufo::models::vibevoice;
template<class T>
std::vector<T> Read(const std::string& path) {
  std::ifstream in(path, std::ios::binary | std::ios::ate);
  if (!in)
    throw std::runtime_error("cannot read " + path);
  const auto n = in.tellg();
  if (n < 0 || static_cast<std::uint64_t>(n) > 512ULL * 1024 * 1024 ||
      n % sizeof(T))
    throw std::runtime_error("invalid trace input shape");
  std::vector<T> out(static_cast<std::size_t>(n) / sizeof(T));
  in.seekg(0);
  in.read(reinterpret_cast<char*>(out.data()), n);
  if (!in)
    throw std::runtime_error("short trace input");
  return out;
}
template<class T>
void Write(const std::filesystem::path& path, const std::vector<T>& data) {
  if (std::filesystem::exists(path))
    throw std::runtime_error("trace already exists");
  std::ofstream out(path, std::ios::binary);
  out.write(reinterpret_cast<const char*>(data.data()),
            data.size() * sizeof(T));
  if (!out)
    throw std::runtime_error("trace write failed");
}
int main(int argc, char** argv) {
  try {
    std::map<std::string, std::string> args;
    for (int i = 1; i < argc; i += 2) {
      if (i + 1 == argc)
        throw std::invalid_argument("expected --name value");
      if (!args.emplace(argv[i], argv[i + 1]).second)
        throw std::invalid_argument("duplicate argument");
    }
    if ((args.contains("--teacher") && args.contains("--draft")) ||
        (args.contains("--verify-teacher") &&
         (args.contains("--teacher") || args.contains("--draft"))))
      throw std::invalid_argument(
          "teacher and draft diagnostics are separate modes");
    const auto output = std::filesystem::path(args.at("--out"));
    if (!std::filesystem::create_directory(output))
      throw std::runtime_error("output must be a new directory");
    const auto waveform = Read<float>(args.at("--input"));
    const auto noise_mode = v::ParseNoiseMode(
        args.contains("--noise-mode") ? args.at("--noise-mode") : "sample");
    const auto noise = noise_mode == v::NoiseMode::kSample
                           ? Read<float>(args.at("--noise"))
                           : std::vector<float>{};
    const auto prompt = Read<std::uint32_t>(args.at("--prompt"));
    auto files = std::make_shared<v::ModelFiles>(args.at("--model"));
    auto weights = std::make_shared<v::hip::DeviceWeights>(files);
    v::hip::AudioEncoder encoder(weights);
    v::hip::AudioTrace audio;
    const auto* embeddings =
        encoder.Encode(waveform,
                       {.seed = 42,
                        .sample = noise_mode == v::NoiseMode::kSample,
                        .captured_additive_noise = noise},
                       {}, &audio);
    Write(output / "acoustic.f32", audio.acoustic);
    Write(output / "semantic.f32", audio.semantic);
    Write(output / "projected.f32", audio.projected);
    // Optional official embeddings isolate decoder arithmetic from encoder
    // error.
    v::hip::Buffer<float> official;
    if (args.contains("--projected-input")) {
      const auto x = Read<float>(args.at("--projected-input"));
      if (x.size() != encoder.tokens() * v::kHidden)
        throw std::invalid_argument("official embedding shape mismatch");
      official.Reset(x.size());
      v::hip::Check(hipMemcpy(official.get(), x.data(),
                              x.size() * sizeof(float), hipMemcpyHostToDevice),
                    "upload official embeddings");
      embeddings = official.get();
    }
    const auto context =
        args.contains("--context")
            ? std::stoull(args.at("--context"))
            : prompt.size() + std::stoull(args.at("--max-new")) + 8;
    v::hip::TextDecoder decoder(
        weights, context,
        v::ParseAttentionMode(args.contains("--attention-mode")
                                  ? args.at("--attention-mode")
                                  : "eager"));
    std::unique_ptr<v::hip::DFlash> draft;
    const auto draft_load_started = std::chrono::steady_clock::now();
    if (args.contains("--draft")) {
      auto draft_files = v::dflash::LoadFiles(args.at("--draft"));
      auto draft_weights = std::make_shared<v::hip::DeviceWeights>(draft_files);
      draft = std::make_unique<v::hip::DFlash>(weights, draft_weights, context);
    }
    const auto draft_load_seconds =
        std::chrono::duration<double>(std::chrono::steady_clock::now() -
                                      draft_load_started)
            .count();
    const auto decode_started = std::chrono::steady_clock::now();
    v::hip::TextTrace text;
    if (args.contains("--verify-teacher")) {
      auto forced = Read<std::uint32_t>(args.at("--verify-teacher"));
      if (forced.size() < 9 || std::stoull(args.at("--max-new")) < 9)
        throw std::invalid_argument(
            "row verification needs at least9 teacher IDs/budget");
      forced.resize(9);
      (void)decoder.TraceTeacher(prompt, embeddings, encoder.tokens(), forced,
                                 text);
      Write(output / "ordinary_teacher_logits.f32", text.teacher_logits);
      Write(output / "teacher_input.u32", forced);
      auto report = gufo::json::Value::array();
      for (std::size_t rows : {1U, 2U, 4U, 8U}) {
        const auto actual =
            decoder.TraceVerification(prompt, embeddings, encoder.tokens(),
                                      std::span(forced).first(rows));
        const auto* expected = text.teacher_logits.data() + 152064;
        const bool same = std::memcmp(actual.data(), expected,
                                      actual.size() * sizeof(float)) == 0;
        Write(output / ("verify" + std::to_string(rows) + ".f32"), actual);
        auto item = gufo::json::Value::object();
        item["rows"] = std::int64_t(rows);
        item["bitwise_equal"] = same;
        report.push_back(std::move(item));
        if (!same)
          throw std::runtime_error(
              "full target verification row logits differ from M1");
      }
      std::ofstream metadata(output / "target-row-parity.json");
      metadata << report.dump() << '\n';
      if (!metadata)
        throw std::runtime_error("row parity receipt failed");
      std::cout
          << "Full target B1/2/4/8 raw-logit parity with ordinary M1 PASS\n";
      return 0;
    }
    std::vector<std::uint32_t> ids;
    std::vector<std::uint32_t> teacher;
    if (args.contains("--teacher")) {
      teacher = Read<std::uint32_t>(args.at("--teacher"));
      const auto steps = args.contains("--teacher-steps")
                             ? std::stoull(args.at("--teacher-steps"))
                             : std::min<std::size_t>(128, teacher.size());
      if (!steps || steps > teacher.size() ||
          steps > std::stoull(args.at("--max-new")))
        throw std::invalid_argument("invalid teacher trace step budget");
      teacher.resize(steps);
      ids = decoder.TraceTeacher(prompt, embeddings, encoder.tokens(), teacher,
                                 text);
    } else {
      ids = decoder.Generate(prompt, embeddings, encoder.tokens(),
                             std::stoull(args.at("--max-new")), {}, {}, &text,
                             draft.get());
    }
    const auto decode_seconds =
        std::chrono::duration<double>(std::chrono::steady_clock::now() -
                                      decode_started)
            .count();
    if (!teacher.empty()) {
      Write(output / "teacher_logits.f32", text.teacher_logits);
      Write(output / "teacher_greedy.u32", ids);
      Write(output / "teacher_input.u32", teacher);
    }
    Write(output / "layer0.f32", text.layer0);
    Write(output / "logits.f32", text.logits);
    Write(output / "generated.u32", ids);
    auto receipt = gufo::json::Value::object();
    receipt["draft_enabled"] = bool(draft);
    receipt["noise_mode"] =
        noise_mode == v::NoiseMode::kSample ? "sample" : "mean";
    receipt["attention_mode"] = args.contains("--attention-mode")
                                    ? args.at("--attention-mode")
                                    : "eager";
    receipt["context"] = std::int64_t(context);
    receipt["draft_cycles"] = std::int64_t(text.draft_cycles);
    receipt["accepted_draft_tokens"] = std::int64_t(text.accepted_draft_tokens);
    receipt["plain_steps"] = std::int64_t(text.plain_steps);
    receipt["generated_tokens"] = std::int64_t(ids.size());
    receipt["draft_load_seconds"] = draft ? draft_load_seconds : 0.;
    receipt["decode_seconds"] = decode_seconds;
    std::ofstream metadata(output / "speculative.json");
    metadata << receipt.dump() << '\n';
    if (!metadata)
      throw std::runtime_error("speculative receipt write failed");
    std::cout << "Native HIP component trace complete; tokens=" << ids.size()
              << "\n";
    return 0;
  } catch (const std::exception& e) {
    std::cerr << e.what() << "\n";
    return 1;
  }
}
