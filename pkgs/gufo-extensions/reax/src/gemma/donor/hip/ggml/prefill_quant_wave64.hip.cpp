// SPDX-License-Identifier: MIT
// Excerpt of Gufo src/families/qwen/kernels/prefill_quant_wave64.hip at
// upstream 1c75887b (gufo-org/gufo): the paths Gemma 4 dispatches for the
// formats its loader accepts, in the gemma4 extension namespace.
#if defined(ENGINE_ENABLE_HIP)
#include "hip/ggml/prefill_quant_gemm.hpp"

namespace reax::gemma::native_donor::ggml::detail {

bool TryLaunchQuantPrefillWave64(::gufo::core::GgmlType type, const void* w,
                                 const void* x, float* y, std::size_t batch,
                                 std::size_t m, std::size_t k,
                                 hipStream_t stream) {
  if (batch < 96 || m < 1024 || k < 1024 || k % 256 != 0) {
    return false;
  }
  const dim3 grid(static_cast<unsigned>((batch + 127) / 128),
                  static_cast<unsigned>((m + 127) / 128));
  const auto launch = [&]<::gufo::core::GgmlType Type>() {
    constexpr bool square = Type == ::gufo::core::GgmlType::kQ8_0;
    WKQuantA8BlockedWmmaGEMMKernel<128, 128, 2, square ? 2 : 4, square ? 2 : 1,
                                   Type, 64>
        <<<grid, 256, 0, stream>>>(w, x, y, batch, m, k);
  };
  switch (type) {
    case ::gufo::core::GgmlType::kQ4_K:
      launch.template operator()<::gufo::core::GgmlType::kQ4_K>();
      return true;
    case ::gufo::core::GgmlType::kQ5_K:
      launch.template operator()<::gufo::core::GgmlType::kQ5_K>();
      return true;
    case ::gufo::core::GgmlType::kQ6_K:
      launch.template operator()<::gufo::core::GgmlType::kQ6_K>();
      return true;
    case ::gufo::core::GgmlType::kQ8_0:
      launch.template operator()<::gufo::core::GgmlType::kQ8_0>();
      return true;
    default:
      return false;
  }
}

}  // namespace reax::gemma::native_donor::ggml::detail
#endif
