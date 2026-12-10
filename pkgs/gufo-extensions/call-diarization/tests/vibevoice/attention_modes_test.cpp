// Explicit GPU operator diagnostic; no pretrained model or audio is loaded.
#include <cmath>
#include <cstring>
#include <iostream>

#include "../../src/vibevoice/hip/device.hpp"
#include "../../src/vibevoice/hip/text_ops.hpp"

namespace h = gufo::models::vibevoice::hip;
float B(float x) { return float(hip_bfloat16(x)); }
void Check(std::size_t count, bool fp32, bool nonzero_score) {
  constexpr std::size_t rows = 2, width = 3584, kv = 512;
  h::Stream stream;
  h::Buffer<float> q(rows * width), k(count * kv), v(count * kv),
      output(rows * width), scratch(rows * 28 * count), decode(width);
  h::Buffer<hip_bfloat16> rounded(rows * width);
  std::vector<float> queries(rows * width), keys(count * kv), values(count * kv);
  if (nonzero_score) {
    for (std::size_t row = 0; row < rows; ++row)
      for (std::size_t head = 0; head < 28; ++head)
        for (std::size_t d = 0; d < 3; ++d)
          queries[(row * 28 + head) * 128 + d] = .50390625F;
    for (std::size_t head = 0; head < 4; ++head) {
      for (std::size_t d = 0; d < 3; ++d)
        keys[head * count * 128 + d] = .50390625F;
      for (std::size_t d = 0; d < 128; ++d)
        values[head * count * 128 + d] = 1.F;
    }
  } else {
    for (std::size_t t = count - 4; t < count; ++t)
      for (std::size_t head = 0; head < 4; ++head)
        for (std::size_t d = 0; d < 128; ++d)
          values[(head * count + t) * 128 + d] = float(head + 1) * .125F;
  }
  for (const auto& pair : {std::pair{q.get(), &queries}, {k.get(), &keys}, {v.get(), &values}})
    h::Check(hipMemcpyAsync(pair.first, pair.second->data(), pair.second->size() * 4,
                               hipMemcpyHostToDevice, stream), "upload analytical attention");
  h::LaunchTextBatchedAttention(q.get(), k.get(), v.get(), output.get(), rounded.get(),
      0, count - rows, rows, count, 28, 4, 128, stream, scratch.get(), fp32);
  h::Check(hipStreamSynchronize(stream), "analytical attention");
  std::vector<float> actual(rows * width);
  h::Check(hipMemcpy(actual.data(), output.get(), actual.size() * 4,
                         hipMemcpyDeviceToHost), "read analytical attention");
  for (std::size_t row = 0; row < rows; ++row)
    for (std::size_t head = 0; head < 28; ++head)
      for (std::size_t d = 0; d < 128; ++d) {
        const auto visible = count - 1 + row;
        double expected;
        if (nonzero_score) {
          const float dot = 3.F * .50390625F * .50390625F,
                      scale = 1.F / std::sqrt(128.F),
                      score = fp32 ? dot * scale : B(B(dot) * scale);
          expected = std::exp(double(score)) /
                     (std::exp(double(score)) + double(visible - 1));
          if (!fp32) expected = B(float(expected));
        } else {
          const auto probability = fp32 ? 1.F / float(visible) : B(1.F / float(visible));
          expected = double(3 + row) * probability * float(head / 7 + 1) * .125F;
        }
        if (std::abs(actual[row * width + head * 128 + d] - expected) >
            std::max(1e-10, std::abs(expected) * 3e-6))
          throw std::runtime_error("attention mode differs from analytical reference");
      }
  if (count >= 64) {
    if (!h::LaunchTextDecodeAttention(q.get() + width, k.get(), v.get(), decode.get(),
            rounded.get(), 0, count - 1, count, 28, 4, 128, stream, scratch.get(), fp32))
      throw std::runtime_error("supported decode attention was rejected");
    h::Check(hipStreamSynchronize(stream), "decode mode parity");
    std::vector<float> decoded(width);
    h::Check(hipMemcpy(decoded.data(), decode.get(), decoded.size() * 4,
                           hipMemcpyDeviceToHost), "read decode mode parity");
    if (std::memcmp(decoded.data(), actual.data() + width, width * 4))
      throw std::runtime_error("decode/batched attention mode bits differ");
  }
}
int main(int argc, char** argv) {
  if (argc != 2 || std::strcmp(argv[1], "--gpu-test")) return 77;
  try {
    for (auto context : {63, 96, 20000})
      for (bool fp32 : {false, true})
        for (bool nonzero : {false, true})
          Check(context, fp32, nonzero);
    std::cout << "Eager/math analytical scores/probabilities, causal GQA and decode parity PASS\n";
    return 0;
  } catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
  }
}
