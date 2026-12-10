// GPU-only: invoked explicitly under the coordinator's exclusive GPU lock.
#include <cassert>
#include <cmath>
#include <cstring>
#include <iostream>

#include "../../src/vibevoice/hip/device.hpp"
#include "../../src/vibevoice/hip/text_ops.hpp"
namespace h = gufo::models::vibevoice::hip;
float B(float x) {
  return static_cast<float>(hip_bfloat16(x));
}
void Check(std::size_t context, bool compare_lds) {
  constexpr std::size_t rows = 2, qwidth = 3584, kvwidth = 512, heads = 28,
                        dim = 128;
  h::Stream stream;
  h::Buffer<float> q(rows * qwidth), k(context * kvwidth), v(context * kvwidth),
      output(rows * qwidth), other(rows * qwidth),
      scratch(rows * heads * context);
  h::Buffer<hip_bfloat16> rounded(rows * qwidth);
  h::Check(hipMemsetAsync(q.get(), 0, q.size() * 4, stream), "clear queries");
  h::Check(hipMemsetAsync(k.get(), 0, k.size() * 4, stream), "clear keys");
  std::vector<float> values(context * kvwidth);
  for (std::size_t t = context - 4; t < context; ++t)
    for (std::size_t head = 0; head < 4; ++head)
      for (std::size_t d = 0; d < dim; ++d)
        values[(head * context + t) * dim + d] = float(head + 1) * 0.125F;
  h::Check(hipMemcpyAsync(v.get(), values.data(), values.size() * 4,
                          hipMemcpyHostToDevice, stream),
           "upload analytic values");
  const auto start = static_cast<std::uint32_t>(context - rows),
             cap = static_cast<std::uint32_t>(context);
  h::LaunchTextBatchedAttention(q.get(), k.get(), v.get(), output.get(),
                                rounded.get(), 0, start, rows, cap, 28, 4, 128,
                                stream, scratch.get());
  h::Check(hipStreamSynchronize(stream), "long attention execution");
  h::Check(hipGetLastError(), "long attention launch");
  std::vector<float> actual(rows * qwidth);
  h::Check(hipMemcpy(actual.data(), output.get(), actual.size() * 4,
                     hipMemcpyDeviceToHost),
           "read analytic attention");
  for (std::size_t row = 0; row < rows; ++row)
    for (std::size_t head = 0; head < heads; ++head)
      for (std::size_t d = 0; d < dim; ++d) {
        const auto visible = context - 1 + row;
        const auto active = 3 + row;
        const float expected = float(active) * B(1.0F / float(visible)) *
                               float(head / 7 + 1) * 0.125F;
        assert(std::abs(actual[row * qwidth + head * dim + d] - expected) <
               1e-6F);
      }
  if (compare_lds) {
    h::LaunchTextBatchedAttention(q.get(), k.get(), v.get(), other.get(),
                                  rounded.get(), 0, start, rows, cap, 28, 4,
                                  128, stream);
    h::Check(hipStreamSynchronize(stream), "LDS attention execution");
    std::vector<float> local(actual.size());
    h::Check(hipMemcpy(local.data(), other.get(), local.size() * 4,
                       hipMemcpyDeviceToHost),
             "read LDS attention");
    assert(std::memcmp(actual.data(), local.data(), actual.size() * 4) == 0);
  } else {
    bool rejected = false;
    try {
      h::LaunchTextBatchedAttention(q.get(), k.get(), v.get(), other.get(),
                                    rounded.get(), 0, start, rows, cap, 28, 4,
                                    128, stream);
    } catch (const std::length_error&) {
      rejected = true;
    }
    assert(rejected);
  }
  assert(h::LaunchTextDecodeAttention(q.get() + qwidth, k.get(), v.get(),
                                      other.get(), rounded.get(), 0, cap - 1,
                                      cap, 28, 4, 128, stream, scratch.get()));
  h::Check(hipStreamSynchronize(stream), "decode global attention");
  std::vector<float> decode(qwidth);
  h::Check(hipMemcpy(decode.data(), other.get(), decode.size() * 4,
                     hipMemcpyDeviceToHost),
           "read global decode");
  assert(std::memcmp(decode.data(), actual.data() + qwidth, qwidth * 4) == 0);
}
int main() {
  Check(96, true);
  Check(20000, false);
  std::cout << "Native attention LDS/global parity and20K causal analytic "
               "reference PASS\n";
}
