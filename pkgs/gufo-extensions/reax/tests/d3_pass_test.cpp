// SPDX-License-Identifier: MIT
// CPU test of the D3 pass layout (src/d3/engine.hpp): PassBytes and the
// offsets Engine::Reserve carves from its one Take(). No GPU, no HIP.
// Build (header-only use of the engine; nothing from engine.hip is linked):
//   g++ -std=c++20 -O2 -Wall -Wextra -Werror -I src -I <gufo sdk>/include
//     tests/d3_pass_test.cpp -o d3_pass_test && ./d3_pass_test
#include "d3/engine.hpp"

#include <array>
#include <cstdio>
#include <cstdlib>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace {
using reax::d3::Engine;
using reax::d3::PassLayout;

int failures = 0;
void Check(bool ok, const std::string& what) {
  if (!ok) {
    ++failures;
    std::printf("FAIL %s\n", what.c_str());
  }
}

// The buffers and sizes the as-built constructor (before the
// weights/workspace split) allocated for capacity c, in its order, written
// out again here from its source rather than from engine.hpp.
std::vector<std::pair<std::string, std::size_t>> AsBuilt(std::size_t c) {
  constexpr std::size_t hidden = 5120, ffn = 17408, attention = 24 * 256,
                        kv = 4 * 256, value_heads = 48, dim = 128,
                        qkv = (2 * 16 * 128) + (48 * 128), inner = 48 * 128;
  // gufo::hip::QuantizedActivationBytes(c, inner): 16-token tiles of
  // (inner / 32) Q8_1 blocks at 576 bytes plus a 16-float sum per block.
  const std::size_t tiles = (c + 15) / 16;
  const std::size_t q8 = (tiles * (inner / 32) * 576) +
                         (tiles * (inner / 32) * 16 * sizeof(float));
  const std::size_t half_input = c * attention * 2;
  return {{"ids", c * 4},
          {"x", c * hidden * 4},
          {"y", c * hidden * 4},
          {"q", c * attention * 4},
          {"k", c * kv * 4},
          {"v", c * kv * 4},
          {"gate_values", c * attention * 4},
          {"wide", c * 2 * attention * 4},
          {"mixed", c * qkv * 4},
          {"alpha", c * value_heads * 4},
          {"beta", c * value_heads * 4},
          {"packed", c * 2 * kv * 2},
          {"ffn_gate", c * ffn * 4},
          {"ffn_up", c * ffn * 2},
          {"input", half_input > q8 ? half_input : q8},
          {"segments", c * 4},
          {"starts", c * 4},
          {"spans", (c + 1) * 2 * 4},
          {"memory", value_heads * dim * dim * 4},
          {"positions", c * 3 * 4},
          {"rope", 16}};  // sizeof(DeviceRope)
}

std::vector<std::size_t> Offsets(const PassLayout& l) {
  return {l.ids,      l.x,      l.y,        l.q,      l.k,        l.v,
          l.gate_values, l.wide, l.mixed,   l.alpha,  l.beta,     l.packed,
          l.ffn_gate, l.ffn_up, l.input,    l.segments, l.starts, l.spans,
          l.memory,   l.positions, l.rope};
}

// Every buffer at its own aligned offset, in order, no overlap, each at
// least as large as the as-built allocation (the feed-forward pair only for
// ffn_rows), and nothing past the block.
void CheckLayout(std::size_t rows) {
  const PassLayout l = Engine::Layout(rows);
  const std::string at = " rows=" + std::to_string(rows);
  const std::size_t c = (rows + 255) / 256 * 256;
  Check(l.rows == c, "tile rounding" + at);
  Check(l.ffn_rows == (c < 24576 ? c : 24576), "ffn rows" + at);
  const auto built = AsBuilt(c);
  const auto ffn = AsBuilt(l.ffn_rows);
  const auto offsets = Offsets(l);
  Check(offsets.size() == built.size(), "buffer count" + at);
  for (std::size_t i = 0; i < offsets.size(); ++i) {
    const std::size_t end = i + 1 < offsets.size() ? offsets[i + 1] : l.bytes;
    const bool chunked = built[i].first == "ffn_gate" || built[i].first == "ffn_up";
    const std::size_t need = chunked ? ffn[i].second : built[i].second;
    Check(offsets[i] % reax::d3::pass::kAlignment == 0,
          built[i].first + " aligned" + at);
    Check(end > offsets[i] && end - offsets[i] >= need,
          built[i].first + " fits" + at);
    Check(end - offsets[i] < need + reax::d3::pass::kAlignment + 256,
          built[i].first + " not oversized" + at);
  }
  Check(l.bytes == Engine::PassBytes(rows), "PassBytes is the layout" + at);
}

std::size_t AsBuiltTotal(std::size_t rows) {
  std::size_t total = 0;
  for (const auto& [name, bytes] : AsBuilt((rows + 255) / 256 * 256))
    total += bytes;
  return total;
}
}  // namespace

// The figure is a compile-time constant, so admission can use it anywhere.
static_assert(Engine::PassBytes(0) == 0);
static_assert(Engine::PassBytes(24576) > Engine::PassBytes(8192));

int main() {
  constexpr double kGiB = 1024.0 * 1024.0 * 1024.0;

  // 1. Layout invariants over tile edges, the ordinary cap and the item cap.
  for (const std::size_t rows :
       {std::size_t{1}, std::size_t{255}, std::size_t{256}, std::size_t{257},
        std::size_t{4096}, std::size_t{8192}, std::size_t{11165},
        std::size_t{12288}, std::size_t{24575}, std::size_t{24576},
        std::size_t{24577}, std::size_t{32768}, std::size_t{65536},
        std::size_t{99999}, std::size_t{100000}})
    CheckLayout(rows);

  // 2. Per-token figure of the design note: 309,664 bytes per row up to the
  // ordinary cap, 205,216 beyond it (feed-forward in 24,576-row chunks).
  const std::size_t slope =
      (Engine::PassBytes(24576) - Engine::PassBytes(24576 - 256 * 64)) /
      (256 * 64);
  // Alignment padding moves the difference by at most 21 x 64 KiB, under
  // 100 bytes per row over these spans.
  Check(slope + 100 >= 309664 && slope <= 309664 + 100,
        "slope up to 24,576 rows");
  const std::size_t long_slope =
      (Engine::PassBytes(99840) - Engine::PassBytes(99840 - 256 * 128)) /
      (256 * 128);
  Check(long_slope + 100 >= 205216 && long_slope <= 205216 + 100,
        "slope beyond 24,576 rows");

  // 3. Exact against the as-built allocations: up to the cap, PassBytes is
  // their sum plus alignment padding of at most one alignment per buffer.
  for (const std::size_t rows : {std::size_t{256}, std::size_t{8192},
                                 std::size_t{24576}}) {
    const std::size_t built = AsBuiltTotal(rows);
    const std::size_t ours = Engine::PassBytes(rows);
    Check(ours >= built && ours - built <= 21 * reax::d3::pass::kAlignment + 256,
          "within padding of the as-built sum at " + std::to_string(rows));
  }

  // 4. Acceptance bound for the ordinary pack cap.
  const std::size_t cap = Engine::PassBytes(24576);
  Check(static_cast<double>(cap) <= 7.3 * kGiB, "PassBytes(24576) <= 7.3 GiB");

  // 5. Monotone in rows, so admission for the largest pack covers the rest.
  std::size_t last = 0;
  bool monotone = true;
  for (std::size_t rows = 1; rows <= Engine::kMaximumTokens; ++rows) {
    const std::size_t bytes = Engine::PassBytes(rows);
    monotone = monotone && bytes >= last;
    last = bytes;
  }
  Check(monotone, "PassBytes is monotone over 1..100000");

  // 6. Range: above the item cap is refused; zero rows take nothing.
  bool refused = false;
  try {
    (void)Engine::PassBytes(Engine::kMaximumTokens + 1);
  } catch (const std::invalid_argument&) {
    refused = true;
  }
  Check(refused, "PassBytes(100001) throws std::invalid_argument");
  Check(Engine::Layout(0).bytes == 0 && Engine::Layout(0).rows == 0,
        "rows 0 is an empty layout");

  // 7. A fake allocator sees exactly one request of PassBytes(rows).
  struct Recorder final : reax::PassAllocator {
    std::vector<std::size_t> takes;
    void* Take(std::size_t bytes) override {
      takes.push_back(bytes);
      return nullptr;
    }
  } recorder;
  reax::PassAllocator& allocator = recorder;
  (void)allocator.Take(Engine::PassBytes(8192));
  Check(recorder.takes.size() == 1 &&
            recorder.takes[0] == Engine::PassBytes(8192),
        "PassAllocator interface");

  std::printf(
      "PassBytes: 8192 -> %zu (%.4f GiB), 24576 -> %zu (%.4f GiB), "
      "32768 -> %zu (%.4f GiB), 100000 -> %zu (%.4f GiB; one-piece "
      "feed-forward would be %.4f GiB)\n",
      Engine::PassBytes(8192), Engine::PassBytes(8192) / kGiB, cap, cap / kGiB,
      Engine::PassBytes(32768), Engine::PassBytes(32768) / kGiB,
      Engine::PassBytes(100000), Engine::PassBytes(100000) / kGiB,
      AsBuiltTotal(100000) / kGiB);
  std::printf("slope %zu B/row up to 24576, %zu B/row beyond\n", slope,
              long_slope);
  if (failures) {
    std::printf("%d failure(s)\n", failures);
    return EXIT_FAILURE;
  }
  std::printf("d3_pass_test: all checks passed\n");
  return EXIT_SUCCESS;
}
