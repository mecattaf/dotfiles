// Explicit GPU diagnostic only. The caller must own the exclusive GPU lock.
// Compares raw FP32 projection bits with the production single-token kernel;
// no model, tokenizer, dataset labels, or approximate tolerances are involved.
#include <bit>
#include <cstring>
#include <iostream>

#include "../../src/vibevoice/hip/device.hpp"
#include "../../src/vibevoice/hip/text_ops.hpp"

namespace h = gufo::models::vibevoice::hip;
namespace {
struct Event {
  hipEvent_t value{};
  Event() { h::Check(hipEventCreate(&value), "create timing event"); }
  ~Event() { (void)hipEventDestroy(value); }
};
template<class F>
float Time(F&& call, hipStream_t stream) {
  Event begin, end;
  h::Check(hipEventRecord(begin.value, stream), "begin kernel timing");
  for (int i = 0; i < 3; ++i)
    call();
  h::Check(hipEventRecord(end.value, stream), "end kernel timing");
  h::Check(hipEventSynchronize(end.value), "finish kernel timing");
  float milliseconds;
  h::Check(hipEventElapsedTime(&milliseconds, begin.value, end.value),
           "read kernel timing");
  return milliseconds / 3;
}
std::vector<hip_bfloat16> Values(std::size_t n, std::uint32_t seed) {
  constexpr float scales[]{1.F / 1024, 1.F / 32, 1.F / 4, 2.F};
  std::vector<hip_bfloat16> out(n);
  for (auto& x : out) {
    seed ^= seed << 13;
    seed ^= seed >> 17;
    seed ^= seed << 5;
    x = hip_bfloat16(float(int(seed & 1023) - 512) * scales[(seed >> 10) & 3]);
  }
  return out;
}
void Require(bool condition, const char* message) {
  if (!condition)
    throw std::runtime_error(message);
}
void Check(std::size_t columns, std::vector<std::uint32_t> dimensions) {
  h::Stream stream;
  constexpr std::size_t max_batch = 8;
  const auto x = Values(max_batch * columns, 0x7e95761f);
  h::Buffer<hip_bfloat16> input(x.size());
  h::Check(hipMemcpyAsync(input.get(), x.data(), x.size() * sizeof(x[0]),
                          hipMemcpyHostToDevice, stream),
           "upload block inputs");
  std::vector<h::Buffer<hip_bfloat16>> weights;
  std::vector<h::Buffer<float>> reference, actual;
  std::vector<h::TextDecodeGemvTensor> packed;
  for (std::size_t i = 0; i < dimensions.size(); ++i) {
    const auto weight = Values(columns * dimensions[i], 0x82eaf065 + i);
    weights.emplace_back(weight.size());
    h::Check(
        hipMemcpy(weights.back().get(), weight.data(),
                  weight.size() * sizeof(weight[0]), hipMemcpyHostToDevice),
        "upload projection weights");
    reference.emplace_back(max_batch * dimensions[i]);
    actual.emplace_back(max_batch * dimensions[i]);
    packed.push_back(
        {weights.back().get(), actual.back().get(), dimensions[i]});
  }
  h::Check(hipStreamSynchronize(stream), "finish input uploads");
  for (std::size_t batch = 2; batch <= max_batch; ++batch) {
    auto single = [&] {
      for (std::size_t row = 0; row < batch; ++row) {
        std::vector<h::TextDecodeGemvTensor> outputs;
        for (std::size_t i = 0; i < dimensions.size(); ++i)
          outputs.push_back({weights[i].get(),
                             reference[i].get() + row * dimensions[i],
                             dimensions[i]});
        Require(h::LaunchTextDecodeGemv(outputs.data(), outputs.size(),
                                        input.get() + row * columns, columns,
                                        stream),
                "single-token projection rejected supported geometry");
      }
    };
    auto block = [&] {
      Require(h::LaunchTextBlockGemv(packed.data(), packed.size(), input.get(),
                                     batch, columns, stream),
              "block projection rejected supported geometry");
    };
    single();
    block();
    h::Check(hipStreamSynchronize(stream), "finish parity execution");
    h::Check(hipGetLastError(), "projection launch");
    for (std::size_t i = 0; i < dimensions.size(); ++i) {
      std::vector<float> wanted(batch * dimensions[i]), got(wanted.size());
      h::Check(hipMemcpy(wanted.data(), reference[i].get(), wanted.size() * 4,
                         hipMemcpyDeviceToHost),
               "read single-token projection");
      h::Check(hipMemcpy(got.data(), actual[i].get(), got.size() * 4,
                         hipMemcpyDeviceToHost),
               "read block projection");
      for (std::size_t at = 0; at < got.size(); ++at)
        if (std::bit_cast<std::uint32_t>(wanted[at]) !=
            std::bit_cast<std::uint32_t>(got[at]))
          throw std::runtime_error(
              "projection bit mismatch: K=" + std::to_string(columns) +
              " M=" + std::to_string(batch) + " tensor=" + std::to_string(i) +
              " at=" + std::to_string(at));
    }
    const auto single_ms = Time(single, stream), block_ms = Time(block, stream);
    std::cout << "{\"columns\":" << columns << ",\"batch\":" << batch
              << ",\"outputs\":[";
    for (std::size_t i = 0; i < dimensions.size(); ++i)
      std::cout << (i ? "," : "") << dimensions[i];
    std::cout << "],\"bitwise_equal\":true,\"single_ms\":" << single_ms
              << ",\"block_ms\":" << block_ms << "}\n";
  }
  Require(!h::LaunchTextBlockGemv(packed.data(), packed.size(), input.get(), 9,
                                  columns, stream),
          "block size beyond eight accepted");
  Require(!h::LaunchTextBlockGemv(packed.data(), packed.size(), input.get(), 2,
                                  columns + 1, stream),
          "unaligned vector size accepted");
}
}  // namespace
int main(int argc, char** argv) {
  if (argc != 2 || std::strcmp(argv[1], "--gpu-test")) {
    std::cerr << "Explicit --gpu-test required under exclusive GPU lock\n";
    return 77;
  }
  try {
    Check(8, {3, 5, 7});            // partial waves and unequal fused rows
    Check(2056, {17});              // LDS tile plus one-vector tail
    Check(3584, {3584, 512, 512});  // actual Qwen2.5 fused Q/K/V
    Check(3584, {18944, 18944});    // actual fused gate/up
    Check(18944, {3584});           // actual down projection
    Check(3584, {152064});          // full unpruned target vocabulary
    return 0;
  } catch (const std::exception& e) {
    std::cerr << e.what() << "\n";
    return 1;
  }
}
