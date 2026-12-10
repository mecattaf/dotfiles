#include <fstream>
#include <iostream>
#include <map>

#include "../../src/vibevoice/hip/audio_encoder.hpp"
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
    const auto output = std::filesystem::path(args.at("--out"));
    if (!std::filesystem::create_directory(output))
      throw std::runtime_error("output must be a new directory");
    const auto waveform = Read<float>(args.at("--input"));
    const auto noise = Read<float>(args.at("--noise"));
    const auto prompt = Read<std::uint32_t>(args.at("--prompt"));
    auto files = std::make_shared<v::ModelFiles>(args.at("--model"));
    auto weights = std::make_shared<v::hip::DeviceWeights>(files);
    v::hip::AudioEncoder encoder(weights);
    v::hip::AudioTrace audio;
    const auto* embeddings = encoder.Encode(
        waveform,
        {.seed = 42, .sample = true, .captured_additive_noise = noise}, {},
        &audio);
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
    v::hip::TextDecoder decoder(
        weights, prompt.size() + std::stoull(args.at("--max-new")) + 8,
        v::ParseAttentionMode(args.contains("--attention-mode")
                                  ? args.at("--attention-mode")
                                  : "eager"));
    v::hip::TextTrace text;
    std::vector<std::uint32_t> ids;
    if (args.contains("--teacher")) {
      auto teacher = Read<std::uint32_t>(args.at("--teacher"));
      const auto steps = args.contains("--teacher-steps")
                             ? std::stoull(args.at("--teacher-steps"))
                             : std::min<std::size_t>(128, teacher.size());
      if (!steps || steps > teacher.size() ||
          steps > std::stoull(args.at("--max-new")))
        throw std::invalid_argument("invalid teacher trace step budget");
      teacher.resize(steps);
      ids = decoder.TraceTeacher(prompt, embeddings, encoder.tokens(), teacher,
                                 text);
      Write(output / "teacher_logits.f32", text.teacher_logits);
      Write(output / "teacher_greedy.u32", ids);
      Write(output / "teacher_input.u32", teacher);
    } else {
      ids = decoder.Generate(prompt, embeddings, encoder.tokens(),
                             std::stoull(args.at("--max-new")), {}, {}, &text);
    }
    Write(output / "layer0.f32", text.layer0);
    Write(output / "logits.f32", text.logits);
    Write(output / "generated.u32", ids);
    std::cout << "Native HIP component trace complete; tokens=" << ids.size()
              << "\n";
    return 0;
  } catch (const std::exception& e) {
    std::cerr << e.what() << "\n";
    return 1;
  }
}
