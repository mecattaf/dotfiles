// Finite GPU-only acceptance/cancellation/cache test. No production service.
#include <cstring>
#include <fstream>
#include <iostream>

#include "../../src/vibevoice/dflash_model.hpp"
#include "../../src/vibevoice/hip/dflash.hpp"
#include "../../src/vibevoice/hip/text_decoder.hpp"

namespace v = gufo::models::vibevoice;
template<class T>
std::vector<T> Read(const char* path) {
  std::ifstream input(path, std::ios::binary | std::ios::ate);
  if (!input)
    throw std::runtime_error("cannot read runtime fixture");
  const auto size = input.tellg();
  if (size <= 0 || size > 512 * 1024 * 1024 || size % sizeof(T))
    throw std::runtime_error("invalid runtime fixture shape");
  std::vector<T> out(static_cast<std::size_t>(size) / sizeof(T));
  input.seekg(0);
  input.read(reinterpret_cast<char*>(out.data()), size);
  if (!input)
    throw std::runtime_error("short runtime fixture read");
  return out;
}
void Require(bool condition, const char* message) {
  if (!condition)
    throw std::runtime_error(message);
}
int main(int argc, char** argv) {
  try {
    if (argc != 7)
      throw std::invalid_argument(
          "expected model draft-file prompt projected expected-IDs new-output");
    const auto output = std::filesystem::path(argv[6]);
    if (!std::filesystem::create_directory(output))
      throw std::invalid_argument("output must be new");
    const auto prompt = Read<std::uint32_t>(argv[3]);
    const auto projected = Read<float>(argv[4]);
    const auto expected = Read<std::uint32_t>(argv[5]);
    Require(projected.size() % v::kHidden == 0, "projected shape mismatch");
    const auto audio_tokens = projected.size() / v::kHidden;
    auto files = std::make_shared<v::ModelFiles>(argv[1]);
    auto weights = std::make_shared<v::hip::DeviceWeights>(files);
    // This exercises actual native optional-component flat-file loading.
    auto draft_weights =
        std::make_shared<v::hip::DeviceWeights>(v::dflash::LoadFiles(argv[2]));
    v::hip::Buffer<float> audio(projected.size());
    v::hip::Check(
        hipMemcpy(audio.get(), projected.data(),
                  projected.size() * sizeof(float), hipMemcpyHostToDevice),
        "upload runtime projected input");
    v::hip::TextDecoder decoder(weights, 73728, v::AttentionMode::kAotriton);
    v::hip::DFlash draft(weights, draft_weights, 73728);
    auto report = gufo::json::Value::array();
    const auto check = [&](v::hip::TextDecoder& target,
                           v::hip::DFlash& proposer, std::size_t budget,
                           const char* label) {
      v::hip::TextTrace trace;
      const auto got = target.Generate(prompt, audio.get(), audio_tokens,
                                       budget, {}, {}, &trace, &proposer);
      Require(got.size() == std::min(budget, expected.size()) &&
                  std::equal(got.begin(), got.end(), expected.begin()),
              "budget/draft changed target prefix");
      Require(
          proposer.ContextTokens() == prompt.size() + got.size() - 1,
          "committed cache frontier differs from exact unfed-anchor contract");
      auto row = gufo::json::Value::object();
      row["case"] = label;
      row["budget"] = std::int64_t(budget);
      row["tokens"] = std::int64_t(got.size());
      row["draft_cycles"] = std::int64_t(trace.draft_cycles);
      row["accepted_proposals"] = std::int64_t(trace.accepted_draft_tokens);
      row["plain_steps"] = std::int64_t(trace.plain_steps);
      row["frontier"] = std::int64_t(proposer.ContextTokens());
      row["exact_prefix"] = true;
      report.push_back(std::move(row));
    };
    for (std::size_t budget : {1U, 2U, 7U, 8U, 9U, 15U, 64U})
      check(decoder, draft, budget, "budget");
    bool stop = false, cancelled = false;
    try {
      (void)decoder.Generate(
          prompt, audio.get(), audio_tokens, 64, [&] { return stop; },
          [&](std::span<const std::uint32_t> ids) {
            stop = ids.size() >= 9;
            return !stop;
          },
          nullptr, &draft);
    } catch (const std::runtime_error& error) {
      cancelled = stop && std::string_view(error.what()).find("cancelled") !=
                              std::string_view::npos;
    }
    Require(cancelled, "native DFlash cancellation was not observed");
    stop = false;
    check(decoder, draft, 64, "reset-after-cancellation");
    // Tight capacity forces native one-token fallback; no speculative overrun
    // or false extension of target/draft frontiers is allowed.
    v::hip::TextDecoder tight(weights, prompt.size() + 7,
                              v::AttentionMode::kAotriton);
    v::hip::DFlash tight_draft(weights, draft_weights, prompt.size() + 7);
    check(tight, tight_draft, 7, "near-context-fallback");
    std::ofstream receipt(output / "runtime-contracts.json");
    receipt << report.dump() << '\n';
    if (!receipt)
      throw std::runtime_error("runtime receipt write failed");
    std::cout << "Native DFlash budget/EOS, exact cache frontier, "
                 "cancellation/reset, near-context fallback PASS\n";
    return 0;
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
