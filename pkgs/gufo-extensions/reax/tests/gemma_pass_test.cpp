// SPDX-License-Identifier: Apache-2.0
// CPU check of the Gemma decision pass memory (no HIP): Engine::PassBytes
// against an independent per-buffer sum, the decision layout's buffers, and
// the MLP row chunks for every forward width up to 32,768 rows. Header-only
// apart from the Gufo SDK headers; from the module directory:
//   g++ -std=c++20 -O2 -Wall -Wextra -Werror -Isrc -Isrc/gemma -Isrc/gemma/donor
//     -I<gufo>/include -I<gufo> tests/gemma_pass_test.cpp -o gemma_pass_test
#include "engine.hpp"
#include <cstdint>
#include <cstdio>
#include <iostream>
#include <stdexcept>
#include <string>

namespace {
namespace rocm = reax::gemma::native_donor::rocm;
using reax::gemma::Engine;

void Require(bool yes, const std::string& message) {
  if (!yes) throw std::runtime_error(message);
}

constexpr std::uint64_t kMiB = std::uint64_t{1} << 20;
constexpr double kGiB = 1024.0 * 1024.0 * 1024.0;

std::uint64_t Align(std::uint64_t n, std::uint64_t a) { return (n + a - 1) / a * a; }

// The decision pass of the dense 31B geometry, written out buffer by buffer
// from the model shape (hidden 5376, MLP 21504, 32 x 512 query dims, sliding
// K/V rows 16 x 256), without the header's arithmetic.
std::uint64_t ExpectedPassBytes(std::uint64_t n) {
  const std::uint64_t c = n < 4096 ? n : 4096;   // MLP chunk rows
  const auto a = [](std::uint64_t bytes) { return Align(bytes, 256); };
  const std::uint64_t scratch =
      a(4 * n)                      // token ids
      + a(4)                        // one readout row index
      + a(4 * n)                    // global key ends
      + a(5376 * 4 * n) * 2         // residual x and normed h (FP32)
      + a(32 * 512 * 4 * n)         // queries after QkvPost (FP32)
      + a((16384 + 2 * 4096) * 4 * n)  // fused [q | k | v] projection (FP32)
      + a(5376 * 4 * n)             // attention / MLP output o (FP32)
      + a(16384 * 2 * n)            // binary16 projection inputs
      + a(5376 * 4)                 // gathered marker row
      + a(2 * 21504 * 4 * c)        // FP32 [gate | up] chunk
      + a(21504 * 2 * c);           // binary16 down input chunk
  const std::uint64_t cache = a(4096 * 2 * n) + a(4096 * 2 * n);  // one K slab, one V slab
  return Align(scratch, 2 * kMiB) + Align(cache, 2 * kMiB);
}

// What the as-built engine allocated for capacity n (Executor(n, 1, n) scratch
// plus CreateCache(n)), for the report only: 619,144 B of scratch per row and
// 870,400 B of per-layer KV per token, before partials and fixed buffers.
std::uint64_t AsBuiltPerRowBytes(std::uint64_t n) { return n * (619144 + 870400); }

void CheckLayout(std::uint32_t rows) {
  const auto l = rocm::PlanDecision(rocm::kDense31BWidths, rows);
  const std::uint64_t n = rows;
  const std::uint64_t c = l.mlp_rows;
  Require(c == (rows < 4096 ? rows : 4096), "mlp rows");
  // Buffers in order, each 256-aligned, none overlapping the next.
  const std::uint64_t starts[] = {l.tokens, l.logit_index, l.key_ends, l.x, l.h, l.q, l.k,
                                  l.o, l.x_half, l.hsel, l.gate, l.mlp_half};
  const std::uint64_t sizes[] = {4 * n, 4, 4 * n, 5376 * 4 * n, 5376 * 4 * n,
                                 16384 * 4 * n, 24576 * 4 * n, 5376 * 4 * n,
                                 16384 * 2 * n, 5376 * 4, 43008 * 4 * c, 21504 * 2 * c};
  for (std::size_t i = 0; i < std::size(starts); ++i) {
    Require(starts[i] % 256 == 0, "buffer alignment");
    const std::uint64_t end = starts[i] + sizes[i];
    const std::uint64_t next = i + 1 < std::size(starts) ? starts[i + 1] : l.scratch;
    Require(end <= next, "buffer " + std::to_string(i) + " overlaps at rows " +
                             std::to_string(rows));
  }
  Require(l.v == l.k + 4096 * 4 * n, "separate-V offset inside the fused rows");
  Require(l.up == l.gate + 21504 * 4 * c && l.up + 21504 * 4 * c <= l.mlp_half,
          "up rows inside the gate chunk");
  Require(l.scratch % (2 * kMiB) == 0 && l.cache % (2 * kMiB) == 0, "2 MiB takes");
  Require(l.value_slab >= 4096 * 2 * n && l.value_slab + 4096 * 2 * n <= l.cache,
          "K and V slabs");
  Require(l.total() == Engine::PassBytes(rows), "PassBytes is the layout total");
}

void CheckChunks(std::uint32_t n) {
  const std::uint32_t chunk = rocm::DecisionMlpChunk(n);
  const std::uint32_t capacity = n < 4096 ? n : 4096;  // a capacity-n executor's buffers
  Require(chunk >= 1 && chunk <= capacity, "chunk exceeds its buffers at " + std::to_string(n));
  if (n <= 4096) {
    Require(chunk == n, "short forwards run the MLP whole");
    return;
  }
  Require(chunk % 128 == 0, "chunk boundaries on token tiles at " + std::to_string(n));
  std::uint32_t count = 0;
  for (std::uint32_t r0 = 0; r0 < n; r0 += chunk) {
    const std::uint32_t rows = n - r0 < chunk ? n - r0 : chunk;
    // DenseF16GeGluGemm needs 96 rows; from 1024 rows DenseF16Gemm keeps the
    // whole forward's planned kernel.
    Require(rows >= 1024, "chunk of " + std::to_string(rows) + " rows at " + std::to_string(n));
    ++count;
  }
  Require(count == (n + 4095) / 4096, "fewest chunks at " + std::to_string(n));
}
}  // namespace

int main() {
  try {
    for (std::uint32_t n = 1; n <= 32768; ++n) {
      CheckChunks(n);
      Require(Engine::PassBytes(n) == ExpectedPassBytes(n),
              "PassBytes(" + std::to_string(n) + ") = " + std::to_string(Engine::PassBytes(n)) +
                  ", expected " + std::to_string(ExpectedPassBytes(n)));
      if (n > 1) Require(Engine::PassBytes(n) >= Engine::PassBytes(n - 1), "PassBytes grows");
    }
    for (std::uint32_t rows : {1U, 17U, 96U, 1000U, 4095U, 4096U, 4097U, 8191U, 8192U,
                               8193U, 16384U, 24576U, 32767U, 32768U})
      CheckLayout(rows);
    // Plan figure: about 11.9 GiB at 32,768 rows; the bar is 12.5 GiB.
    Require(Engine::PassBytes(32768) <= std::uint64_t(12.5 * kGiB), "32k pass over 12.5 GiB");
    for (std::uint32_t rows : {1024U, 4096U, 8192U, 16384U, 32768U}) {
      std::printf("rows %5u  PassBytes %12llu (%6.3f GiB)  as-built >= %6.2f GiB\n", rows,
                  static_cast<unsigned long long>(Engine::PassBytes(rows)),
                  static_cast<double>(Engine::PassBytes(rows)) / kGiB,
                  static_cast<double>(AsBuiltPerRowBytes(rows)) / kGiB);
    }
    std::cout << "gemma_pass_test: ok\n";
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "gemma_pass_test: FAILED: " << error.what() << "\n";
    return 1;
  }
}
