// SPDX-License-Identifier: MIT
// REAX: dense binary16-WMMA GEMMs over compressed-tensors NVFP4 weights
// (Karpo), modelled on half_gemm's DenseF16Gemm / DenseF16GeGluGemm, with
// the NVFP4 decode ported from Gufo 0.41.0's Inkling 2 Mini prefill
// (src/models/inkling2/hip/fast.hip, nib4_to_half / dq_nv16 / ue4m3).
// Provenance and the layout adaptation are recorded in ../VENDORED.md.
#ifndef REAX_GEMMA_DONOR_HIP_NVFP4_GEMM_HPP_
#define REAX_GEMMA_DONOR_HIP_NVFP4_GEMM_HPP_

#include <hip/hip_fp16.h>
#include <hip/hip_runtime.h>

#include <cstddef>
#include <cstdint>

namespace reax::gemma::native_donor::rocm {

/// Weights in the compressed-tensors "nvfp4-pack-quantized" layout, verbatim:
///   packed     [m][k / 2] bytes; element 2i in the low nibble, 2i + 1 in the
///              high nibble; a nibble is an E2M1 code (bit 3 the sign);
///   scales     [m][k / 16] E4M3FN bytes, one per 16 consecutive elements;
///   row_scale  [m] FP32, 1 / weight_global_scale of the row's tensor,
///              computed once in FP32 (nv4_ct.py's `wg0`). A fused tensor
///              (q|k|v, gate|up) carries each segment's own value per row.
/// Weight element (r, j) is E2M1 x E4M3FN, formed exactly in binary16 (at most
/// 6 significant bits, magnitude 2^-10 .. 2688). The GEMM accumulates those
/// products against binary16 activation rows in FP32 on the WMMA cores, and
/// the epilogue multiplies each output row by row_scale[r] in FP32: the
/// global scale is applied once, after the whole K extent, as the release's
/// F.scaled_mm epilogue does.
///
/// Every output keeps UnquantizedF16Gemm's accumulation: per 32-element K
/// block, the first 16 products go to one F32 WMMA chain and the last 16 to a
/// second, in K order, and the chains are added at the end. The result is
/// therefore bitwise equal to UnquantizedF16Gemm over the binary16 matrix
/// E2M1 x E4M3FN followed by an FP32 multiply by row_scale. Every two-chain
/// plan gives the same results.
enum class Nvfp4Plan : std::uint8_t {
  /// Nvfp4F16Gemm: kRows256Tokens64Walk7. Nvfp4F16GeGluGemm: kRows128.
  kAuto,
  /// 128 rows x 128 tokens, waves 2 x 4 (UnquantizedF16Gemm's wide plan).
  kRows128,
  /// 256 rows x 64 tokens, waves 8 x 1, two-block stages.
  kRows256Tokens64,
  /// kRows256Tokens64 walking seven row tiles of a token tile in launch
  /// order (row tiles divisible by seven, else kRows256Tokens64).
  kRows256Tokens64Walk7,
  /// 256 rows x 128 tokens in 512 threads, waves 8 x 2 (32 x 64 wave tiles,
  /// two chains): the weight decode of kRows256Tokens64 serves twice the
  /// tokens.
  kRows256Tokens128,
  /// kRows256Tokens128 walking seven row tiles (as above).
  kRows256Tokens128Walk7,
  /// 256 rows x 64 tokens, waves 4 x 2 (64 x 32 wave tiles).
  kRows256Tokens64Waves4x2,
  /// kRows256Tokens64Waves4x2 walking seven row tiles (as above).
  kRows256Tokens64Waves4x2Walk7,
  /// One F32 chain per output (DenseF16Gemm's Q8_0 order: the 16-element
  /// halves of a K block accumulate one after the other). These round
  /// differently from the plans above (not bitwise equal to them or to
  /// UnquantizedF16Gemm); kept for measurement. 256 x 128, waves 4 x 2:
  kOneChainRows256,
  /// 256 x 128, waves 8 x 1, two-block stages, walking seven row tiles
  /// (DenseF16Gemm's plan for Gemma's 5376-output projections):
  kOneChainRows256Walk7,
};

/// out [batch][m] FP32 = x [batch][k] binary16 rows times W^T, as above.
/// Needs k % 32 == 0; any batch and m. Unsupported shapes launch nothing
/// and return false.
bool Nvfp4F16Gemm(const void* packed, const void* scales,
                  const float* row_scale, const __half* x, float* out,
                  std::size_t batch, std::size_t m, std::size_t k,
                  hipStream_t stream, Nvfp4Plan plan = Nvfp4Plan::kAuto);

/// Gemma 4's fused NVFP4 [gate | up] (m rows: the gate rows, then their up
/// rows; m a multiple of 64) with the GeGLU epilogue of DenseF16GeGluGemm:
/// out [batch][m / 2] binary16 rows of gelu_tanh(g) * u, where g and u are
/// Nvfp4F16Gemm's FP32 outputs (row_scale applied to each before GeGLU).
/// The values equal Nvfp4F16Gemm followed by Gemma's separate GeGLU pass
/// (GeGluPacked with binary16 output). Needs 96 or more rows.
/// `plan`: kRows256Tokens64(Walk7) and kRows256Tokens128(Walk7) take
/// 256-row blocks of 32-row wave tiles (128 outputs), the one-chain plans
/// DenseF16GeGluGemm's Q8_0 256-row plan, kAuto and the rest 128-row blocks
/// (64 outputs). All two-chain plans give the same values.
bool Nvfp4F16GeGluGemm(const void* packed, const void* scales,
                       const float* row_scale, const __half* x, __half* out,
                       std::size_t batch, std::size_t m, std::size_t k,
                       hipStream_t stream, Nvfp4Plan plan = Nvfp4Plan::kAuto);

/// Decodes `rows` x `k` NVFP4 weights to binary16 E2M1 x E4M3FN values
/// [rows][k] (no global scale), the exact matrix the GEMMs multiply. Used to
/// build references and by tests; graph-safe.
bool Nvfp4DecodeHalf(const void* packed, const void* scales, __half* out,
                     std::size_t rows, std::size_t k, hipStream_t stream);

/// Counts the E4M3FN NaN encodings (0x7F, 0xFF) among `count` scale bytes
/// into *nan_count (added to its current value).
void CountNvfp4NanScales(const void* scales, std::size_t count,
                         std::uint32_t* nan_count, hipStream_t stream);

}  // namespace reax::gemma::native_donor::rocm

#endif  // REAX_GEMMA_DONOR_HIP_NVFP4_GEMM_HPP_
