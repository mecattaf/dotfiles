// REAX E2: the packed NVFP4 GEMMs against the binary16 reference, on real
// Karpo layers, plus a microbenchmark against the Q8_0 GEMM.
//
// Input: the directory `nvfp4_decode_test --extract DIR 0,29,59` writes (raw
// packed and scale bytes per projection and manifest.tsv). For each layer
// the four projections the engine runs are built as DeviceModel uploads them:
// fused q|k|v (q|k on global layers), o, fused gate|up and down, each row
// carrying 1 / weight_global_scale of its segment (FP32 division).
//
// Checks, per tensor:
//  1. Nvfp4DecodeHalf equals an independent host decode (E2M1 x E4M3FN in
//     FP32, converted to binary16; exact) bit for bit.
//  2. For 96, 1024 and 4096 rows of the same binary16 inputs:
//     reference = UnquantizedF16Gemm over the host-decoded binary16 weights,
//     then each output row times its row scale in FP32. Every two-chain
//     Nvfp4F16Gemm plan must equal it bit for bit. One-chain plans are
//     reported (max element and normwise relative differences).
//  3. gate|up: Nvfp4F16GeGluGemm against the reference rows passed through
//     Gemma's separate GeGLU pass (kernels.hip.cpp GeGluPackedKernel's
//     GeGluValue and HalfOf, reproduced here with the same build flags).
// Microbenchmark (--bench): 4096 rows on every Gemma projection shape of
// layers 0 and 29: each NVFP4 plan, DenseF16Gemm on Q8_0 weights of the same
// shape with the plan the executor picks (HalfPlan), DenseF16GeGluGemm for
// [gate | up], and UnquantizedF16Gemm (today's binary16 Karpo route). The
// candidates of one shape are timed in interleaved rounds (each round runs
// every candidate once, after two warm-up rounds), so drift in the shared
// CPU/GPU power and memory budget hits them alike; each reports its median
// and minimum and the median over rounds of q8_0_ms / its ms.
//
// Build (gfx1151; same flags as the module's half_gemm.hip.cpp):
//   clang -x hip --offload-arch=gfx1151 --rocm-path=$CLR
//     --rocm-device-lib-path=$DEVICE_LIBS -std=c++20 -O3 -ffast-math
//     -fno-finite-math-only -Isrc/gemma/donor -I$SDK/include
//     -I$HIPCUB/include -I$ROCPRIM/include
//     tests/gpu/nvfp4_gemm_test.hip.cpp src/gemma/donor/hip/nvfp4_gemm.hip.cpp
//     src/gemma/donor/hip/half_gemm.hip.cpp -L$CLR/lib -lamdhip64
// Run: nvfp4_gemm_test <extract-dir> <out.json> [--bench]
// Exit 0 only when every decode and two-chain comparison is bitwise equal.
#include <hip/hip_fp16.h>
#include <hip/hip_runtime.h>

#include <algorithm>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <functional>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "hip/half_gemm.hpp"
#include "hip/nvfp4_gemm.hpp"

namespace rocm = reax::gemma::native_donor::rocm;

#define CHECK_HIP(expr)                                                        \
  do {                                                                         \
    const hipError_t check_status = (expr);                                    \
    if (check_status != hipSuccess) {                                          \
      std::fprintf(stderr, "%s:%d %s: %s\n", __FILE__, __LINE__, #expr,        \
                   hipGetErrorString(check_status));                           \
      std::exit(3);                                                            \
    }                                                                          \
  } while (0)

namespace {

// ------------------------------------------------- reference kernels --
__global__ void ScaleRowsKernel(float* y, const float* row_scale,
                                std::size_t batch, std::size_t m) {
  const std::size_t i =
      static_cast<std::size_t>(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i < batch * m) {
    y[i] = y[i] * row_scale[i % m];
  }
}

// kernels.hip.cpp GeGluValue / HalfOf / GeGluPackedKernel (binary16 out).
__device__ __attribute__((noinline)) float RefGeGluValue(float x, float u) {
  constexpr float kSqrt2OverPi = 0.79788456080286535587989211986876F;
  constexpr float kCoefA = 0.044715F;
  const float g =
      0.5F * x * (1.0F + tanhf(kSqrt2OverPi * x * (1.0F + kCoefA * x * x)));
  return g * u;
}

__device__ __forceinline__ __half RefHalfOf(float v) {
  asm volatile("" : "+v"(v));
  return __float2half(v);
}

__global__ void RefGeGluKernel(const float* gu, __half* out,
                               std::uint32_t width, std::size_t count) {
  const std::size_t i =
      static_cast<std::size_t>(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i < count) {
    const std::size_t slot = i / width;
    const std::size_t col = i % width;
    const float* row = gu + slot * 2 * width;
    out[i] = RefHalfOf(RefGeGluValue(row[col], row[width + col]));
  }
}

unsigned Blocks(std::size_t n) { return static_cast<unsigned>((n + 255) / 256); }

// ------------------------------------------------------- host decode --
float E4m3fn(std::uint8_t b) {
  const int e = (b >> 3) & 15;
  const int m = b & 7;
  float v = e == 0 ? std::ldexp(static_cast<float>(m), -9)
                   : std::ldexp(1.0F + static_cast<float>(m) / 8.0F, e - 7);
  return (b & 0x80) != 0 ? -v : v;
}

std::uint16_t HostHalfBits(float v) {
  const auto h = static_cast<_Float16>(v);
  return std::bit_cast<std::uint16_t>(h);
}

struct Segment {
  std::uint64_t rows{0}, cols{0};
  float wgs{0}, igs{0};
  std::vector<std::uint8_t> packed, scale;
};

struct Tensor {
  std::string name;
  std::uint64_t rows{0}, cols{0};
  bool geglu{false};
  std::vector<std::uint8_t> packed, scale;
  std::vector<float> row_scale;
  std::vector<std::uint16_t> f16;  // host decode, binary16 bits
};

std::vector<std::uint8_t> ReadFile(const std::string& path) {
  std::ifstream in(path, std::ios::binary);
  if (!in) throw std::runtime_error("cannot read " + path);
  return std::vector<std::uint8_t>(std::istreambuf_iterator<char>(in), {});
}

Tensor Build(const std::string& name, const std::vector<const Segment*>& parts,
             bool geglu) {
  Tensor t;
  t.name = name;
  t.geglu = geglu;
  t.cols = parts.front()->cols;
  for (const Segment* s : parts) {
    if (s->cols != t.cols) throw std::runtime_error(name + ": widths differ");
    t.rows += s->rows;
    t.packed.insert(t.packed.end(), s->packed.begin(), s->packed.end());
    t.scale.insert(t.scale.end(), s->scale.begin(), s->scale.end());
    t.row_scale.insert(t.row_scale.end(), s->rows, 1.0F / s->wgs);
  }
  static constexpr float kE2m1[8] = {0.0F, 0.5F, 1.0F, 1.5F, 2.0F, 3.0F, 4.0F, 6.0F};
  t.f16.resize(t.rows * t.cols);
  for (std::uint64_t r = 0; r < t.rows; ++r) {
    for (std::uint64_t j = 0; j < t.cols; ++j) {
      const std::uint8_t byte = t.packed[r * (t.cols / 2) + j / 2];
      const unsigned code = (j & 1) != 0 ? byte >> 4 : byte & 15U;
      const float v = kE2m1[code & 7] * ((code & 8) != 0 ? -1.0F : 1.0F);
      const float s = E4m3fn(t.scale[r * (t.cols / 16) + j / 16]);
      t.f16[r * t.cols + j] = HostHalfBits(v * s);  // exact in binary16
    }
  }
  return t;
}

// ----------------------------------------------------------- compare --
struct Diff {
  std::uint64_t mismatches{0};
  double max_abs{0}, max_rel{0}, normwise{0};
  std::uint64_t first{~std::uint64_t{0}};
};

Diff CompareF32(const std::vector<float>& a, const std::vector<float>& b,
                std::size_t batch, std::size_t m) {
  Diff d;
  for (std::size_t t = 0; t < batch; ++t) {
    double row_max = 0, row_diff = 0;
    for (std::size_t r = 0; r < m; ++r) {
      const std::size_t i = t * m + r;
      const float x = a[i], y = b[i];
      if (std::bit_cast<std::uint32_t>(x) != std::bit_cast<std::uint32_t>(y)) {
        if (d.mismatches++ == 0) d.first = i;
      }
      const double diff = std::fabs(static_cast<double>(x) - static_cast<double>(y));
      if (!std::isfinite(diff)) {
        d.max_abs = d.max_rel = d.normwise = INFINITY;
        continue;
      }
      d.max_abs = std::max(d.max_abs, diff);
      if (y != 0.0F) d.max_rel = std::max(d.max_rel, diff / std::fabs(static_cast<double>(y)));
      row_max = std::max(row_max, std::fabs(static_cast<double>(y)));
      row_diff = std::max(row_diff, diff);
    }
    if (row_max > 0) d.normwise = std::max(d.normwise, row_diff / row_max);
  }
  return d;
}

Diff CompareHalf(const std::vector<std::uint16_t>& a, const std::vector<std::uint16_t>& b) {
  Diff d;
  for (std::size_t i = 0; i < a.size(); ++i) {
    if (a[i] != b[i]) {
      if (d.mismatches++ == 0) d.first = i;
      const double x = static_cast<double>(std::bit_cast<_Float16>(a[i]));
      const double y = static_cast<double>(std::bit_cast<_Float16>(b[i]));
      const double diff = std::fabs(x - y);
      d.max_abs = std::max(d.max_abs, diff);
      if (y != 0) d.max_rel = std::max(d.max_rel, diff / std::fabs(y));
    }
  }
  return d;
}

std::string DiffJson(const Diff& d) {
  std::ostringstream o;
  o << "{\"mismatches\": " << d.mismatches << ", \"max_abs\": " << d.max_abs
    << ", \"max_rel\": " << d.max_rel << ", \"normwise_rel\": " << d.normwise << "}";
  return o.str();
}

struct PlanName {
  rocm::Nvfp4Plan plan;
  const char* name;
  bool two_chains;
};
constexpr PlanName kPlans[] = {
    {rocm::Nvfp4Plan::kRows128, "rows128", true},
    {rocm::Nvfp4Plan::kRows256Tokens64, "rows256_tokens64", true},
    {rocm::Nvfp4Plan::kRows256Tokens64Walk7, "rows256_tokens64_walk7", true},
    {rocm::Nvfp4Plan::kRows256Tokens128, "rows256_tokens128_t512", true},
    {rocm::Nvfp4Plan::kRows256Tokens128Walk7, "rows256_tokens128_t512_walk7", true},
    {rocm::Nvfp4Plan::kRows256Tokens64Waves4x2, "rows256_tokens64_waves4x2", true},
    {rocm::Nvfp4Plan::kRows256Tokens64Waves4x2Walk7, "rows256_tokens64_waves4x2_walk7", true},
    {rocm::Nvfp4Plan::kOneChainRows256, "one_chain_rows256", false},
    {rocm::Nvfp4Plan::kOneChainRows256Walk7, "one_chain_rows256_walk7", false},
};
constexpr PlanName kGeGluPlans[] = {
    {rocm::Nvfp4Plan::kRows128, "rows128", true},
    {rocm::Nvfp4Plan::kRows256Tokens64Walk7, "rows256_tokens64_walk7", true},
    {rocm::Nvfp4Plan::kRows256Tokens128, "rows256_tokens128_t512", true},
    {rocm::Nvfp4Plan::kRows256Tokens128Walk7, "rows256_tokens128_t512_walk7", true},
    {rocm::Nvfp4Plan::kOneChainRows256, "one_chain_rows256", false},
};

// The executor's Q8_0 plan (executor.cpp HalfPlan).
rocm::DenseF16Plan HalfPlan(std::size_t m, std::size_t k) {
  if (m == 5376 && k >= 8192) return rocm::DenseF16Plan::kStagedRowGroups8Walk7;
  return m == 2816 && k == 2112 ? rocm::DenseF16Plan::kRowGroups8 : rocm::DenseF16Plan::kAuto;
}

std::uint64_t SplitMix(std::uint64_t& s) {
  std::uint64_t z = (s += 0x9E3779B97F4A7C15ULL);
  z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
  z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
  return z ^ (z >> 31);
}

struct Timed {
  double median_ms;
  double min_ms;
  std::vector<double> ms;
};

/// Times every candidate once per round, `rounds` rounds after two warm-up
/// rounds, on the null stream.
std::vector<Timed> TimeInterleaved(const std::vector<std::function<void()>>& fns,
                                   int rounds = 15) {
  hipEvent_t a, b;
  CHECK_HIP(hipEventCreate(&a));
  CHECK_HIP(hipEventCreate(&b));
  std::vector<Timed> out(fns.size());
  for (int r = -2; r < rounds; ++r) {
    for (std::size_t c = 0; c < fns.size(); ++c) {
      CHECK_HIP(hipEventRecord(a, nullptr));
      fns[c]();
      CHECK_HIP(hipEventRecord(b, nullptr));
      CHECK_HIP(hipEventSynchronize(b));
      float t = 0;
      CHECK_HIP(hipEventElapsedTime(&t, a, b));
      if (r >= 0) out[c].ms.push_back(t);
    }
  }
  CHECK_HIP(hipEventDestroy(a));
  CHECK_HIP(hipEventDestroy(b));
  for (Timed& t : out) {
    std::vector<double> v = t.ms;
    std::sort(v.begin(), v.end());
    t.median_ms = v[v.size() / 2];
    t.min_ms = v.front();
  }
  return out;
}

}  // namespace

int main(int argc, char** argv) {
  try {
    if (argc < 3) {
      std::fprintf(stderr, "usage: %s <extract-dir> <out.json> [--bench]\n", argv[0]);
      return 2;
    }
    const std::string dir = argv[1];
    const std::string out_path = argv[2];
    const bool bench = argc > 3 && std::string(argv[3]) == "--bench";
    const auto started = std::chrono::steady_clock::now();

    hipDeviceProp_t prop{};
    CHECK_HIP(hipGetDeviceProperties(&prop, 0));

    // Segments by layer and projection.
    std::map<int, std::map<std::string, Segment>> layers;
    {
      std::ifstream manifest(dir + "/manifest.tsv");
      if (!manifest) throw std::runtime_error("no manifest in " + dir);
      std::string line;
      while (std::getline(manifest, line)) {
        std::istringstream f(line);
        int layer;
        std::string proj, wgs, igs;
        Segment s;
        f >> layer >> proj >> s.rows >> s.cols >> wgs >> igs;
        if (!f) throw std::runtime_error("bad manifest line: " + line);
        s.wgs = std::strtof(wgs.c_str(), nullptr);
        s.igs = std::strtof(igs.c_str(), nullptr);
        const std::string stem = dir + "/L" + std::to_string(layer) + "." + proj;
        s.packed = ReadFile(stem + ".packed");
        s.scale = ReadFile(stem + ".scale");
        if (s.packed.size() != s.rows * s.cols / 2 || s.scale.size() != s.rows * s.cols / 16) {
          throw std::runtime_error(stem + ": size mismatch");
        }
        layers[layer].emplace(proj, std::move(s));
      }
    }
    if (layers.empty()) throw std::runtime_error("empty manifest");

    std::vector<Tensor> tensors;
    for (auto& [layer, segs] : layers) {
      const std::string l = "L" + std::to_string(layer) + ".";
      std::vector<const Segment*> qkv{&segs.at("q"), &segs.at("k")};
      if (segs.count("v") != 0) qkv.push_back(&segs.at("v"));
      tensors.push_back(Build(l + (qkv.size() == 3 ? "qkv" : "qk"), qkv, false));
      tensors.push_back(Build(l + "o", {&segs.at("o")}, false));
      tensors.push_back(Build(l + "gate_up", {&segs.at("gate"), &segs.at("up")}, true));
      tensors.push_back(Build(l + "down", {&segs.at("down")}, false));
    }

    // Inputs: binary16 rows, normal with 1% outliers at 16x.
    constexpr std::size_t kMaxBatch = 4096;
    std::size_t max_cols = 0, max_rows = 0;
    for (const Tensor& t : tensors) {
      max_cols = std::max<std::size_t>(max_cols, t.cols);
      max_rows = std::max<std::size_t>(max_rows, t.rows);
    }
    std::vector<std::uint16_t> x_host(kMaxBatch * max_cols);
    {
      std::uint64_t seed = 0x5EED2E2ULL;
      for (auto& v : x_host) {
        const double u1 = (static_cast<double>(SplitMix(seed) >> 11) + 0.5) * 0x1.0p-53;
        const double u2 = static_cast<double>(SplitMix(seed) >> 11) * 0x1.0p-53;
        double g = std::sqrt(-2.0 * std::log(u1)) * std::cos(6.283185307179586 * u2);
        if ((SplitMix(seed) % 100) == 0) g *= 16.0;
        v = HostHalfBits(static_cast<float>(g));
      }
    }
    __half* d_x = nullptr;
    CHECK_HIP(hipMalloc(&d_x, x_host.size() * 2));
    CHECK_HIP(hipMemcpy(d_x, x_host.data(), x_host.size() * 2, hipMemcpyHostToDevice));
    float* d_ref = nullptr;
    float* d_out = nullptr;
    CHECK_HIP(hipMalloc(&d_ref, kMaxBatch * max_rows * 4));
    CHECK_HIP(hipMalloc(&d_out, kMaxBatch * max_rows * 4));
    __half* d_ref_h = nullptr;
    __half* d_out_h = nullptr;
    CHECK_HIP(hipMalloc(&d_ref_h, kMaxBatch * max_rows));  // m / 2 halves per row
    CHECK_HIP(hipMalloc(&d_out_h, kMaxBatch * max_rows));

    bool all_ok = true;
    std::ostringstream checks;
    checks << "[";
    std::ostringstream benches;
    benches << "[";
    bool first_check = true, first_bench = true;
    const std::size_t batches[] = {96, 1024, 4096};

    for (const Tensor& t : tensors) {
      std::uint8_t* d_packed = nullptr;
      std::uint8_t* d_scale = nullptr;
      float* d_rs = nullptr;
      __half* d_w16 = nullptr;
      __half* d_dec = nullptr;
      CHECK_HIP(hipMalloc(&d_packed, t.packed.size()));
      CHECK_HIP(hipMalloc(&d_scale, t.scale.size()));
      CHECK_HIP(hipMalloc(&d_rs, t.row_scale.size() * 4));
      CHECK_HIP(hipMalloc(&d_w16, t.f16.size() * 2));
      CHECK_HIP(hipMalloc(&d_dec, t.f16.size() * 2));
      CHECK_HIP(hipMemcpy(d_packed, t.packed.data(), t.packed.size(), hipMemcpyHostToDevice));
      CHECK_HIP(hipMemcpy(d_scale, t.scale.data(), t.scale.size(), hipMemcpyHostToDevice));
      CHECK_HIP(hipMemcpy(d_rs, t.row_scale.data(), t.row_scale.size() * 4, hipMemcpyHostToDevice));
      CHECK_HIP(hipMemcpy(d_w16, t.f16.data(), t.f16.size() * 2, hipMemcpyHostToDevice));

      // 1. Device decode against the host decode.
      if (!rocm::Nvfp4DecodeHalf(d_packed, d_scale, d_dec, t.rows, t.cols, nullptr)) {
        throw std::runtime_error(t.name + ": decode refused");
      }
      CHECK_HIP(hipDeviceSynchronize());
      std::vector<std::uint16_t> dec(t.f16.size());
      CHECK_HIP(hipMemcpy(dec.data(), d_dec, dec.size() * 2, hipMemcpyDeviceToHost));
      const Diff dd = CompareHalf(dec, t.f16);
      all_ok = all_ok && dd.mismatches == 0;
      checks << (first_check ? "" : ",") << "\n  {\"tensor\": \"" << t.name << "\", \"m\": " << t.rows
             << ", \"k\": " << t.cols << ", \"decode_vs_host\": " << DiffJson(dd) << ", \"batches\": [";
      first_check = false;
      CHECK_HIP(hipFree(d_dec));

      // 2. GEMMs.
      bool first_batch = true;
      for (const std::size_t batch : batches) {
        const std::size_t n_out = batch * t.rows;
        if (!rocm::UnquantizedF16Gemm(d_w16, d_x, d_ref, batch, t.rows, t.cols, nullptr)) {
          throw std::runtime_error(t.name + ": reference refused");
        }
        ScaleRowsKernel<<<Blocks(n_out), 256>>>(d_ref, d_rs, batch, t.rows);
        CHECK_HIP(hipDeviceSynchronize());
        std::vector<float> ref(n_out), got(n_out);
        CHECK_HIP(hipMemcpy(ref.data(), d_ref, n_out * 4, hipMemcpyDeviceToHost));
        checks << (first_batch ? "" : ",") << "\n    {\"batch\": " << batch << ", \"gemm\": {";
        first_batch = false;
        bool first_plan = true;
        for (const PlanName& p : kPlans) {
          CHECK_HIP(hipMemset(d_out, 0xFF, n_out * 4));
          if (!rocm::Nvfp4F16Gemm(d_packed, d_scale, d_rs, d_x, d_out, batch, t.rows, t.cols, nullptr,
                                  p.plan)) {
            throw std::runtime_error(t.name + ": NVFP4 GEMM refused");
          }
          CHECK_HIP(hipDeviceSynchronize());
          CHECK_HIP(hipMemcpy(got.data(), d_out, n_out * 4, hipMemcpyDeviceToHost));
          const Diff d = CompareF32(got, ref, batch, t.rows);
          if (p.two_chains) all_ok = all_ok && d.mismatches == 0;
          checks << (first_plan ? "" : ", ") << "\"" << p.name << "\": " << DiffJson(d);
          first_plan = false;
        }
        checks << "}";
        if (t.geglu) {
          const std::size_t half = t.rows / 2;
          const std::size_t n_h = batch * half;
          RefGeGluKernel<<<Blocks(n_h), 256>>>(d_ref, d_ref_h, static_cast<std::uint32_t>(half), n_h);
          CHECK_HIP(hipDeviceSynchronize());
          std::vector<std::uint16_t> ref_h(n_h), got_h(n_h);
          CHECK_HIP(hipMemcpy(ref_h.data(), d_ref_h, n_h * 2, hipMemcpyDeviceToHost));
          checks << ", \"geglu\": {";
          bool first_g = true;
          for (const PlanName& p : kGeGluPlans) {
            CHECK_HIP(hipMemset(d_out_h, 0xFF, n_h * 2));
            if (!rocm::Nvfp4F16GeGluGemm(d_packed, d_scale, d_rs, d_x, d_out_h, batch, t.rows, t.cols,
                                         nullptr, p.plan)) {
              throw std::runtime_error(t.name + ": NVFP4 GeGLU refused");
            }
            CHECK_HIP(hipDeviceSynchronize());
            CHECK_HIP(hipMemcpy(got_h.data(), d_out_h, n_h * 2, hipMemcpyDeviceToHost));
            const Diff d = CompareHalf(got_h, ref_h);
            if (p.two_chains) all_ok = all_ok && d.mismatches == 0;
            checks << (first_g ? "" : ", ") << "\"" << p.name << "\": " << DiffJson(d);
            first_g = false;
          }
          checks << "}";
        }
        checks << "}";
      }
      checks << "]}";

      // Microbenchmark at 4096 rows (layers 0 and 29 cover every shape).
      if (bench && t.name.rfind("L59.", 0) != 0) {
        constexpr std::size_t batch = 4096;
        const double flop = 2.0 * batch * static_cast<double>(t.rows) * static_cast<double>(t.cols);
        const auto tflops = [&](double ms) { return flop / (ms * 1e-3) / 1e12; };
        // Q8_0 weights of the same shape (random codes, small scales).
        const std::size_t q8_bytes = t.rows * (t.cols / 32) * 34;
        std::vector<std::uint8_t> q8(q8_bytes);
        std::uint64_t seed = 0x0B5E55ULL ^ t.rows ^ (t.cols << 20);
        for (std::size_t b = 0; b < q8_bytes; b += 34) {
          const std::uint16_t d = HostHalfBits(0.001F + static_cast<float>(SplitMix(seed) % 1000) * 1e-5F);
          std::memcpy(&q8[b], &d, 2);
          for (int i = 0; i < 32; ++i) q8[b + 2 + i] = static_cast<std::uint8_t>(SplitMix(seed));
        }
        void* d_q8 = nullptr;
        CHECK_HIP(hipMalloc(&d_q8, q8_bytes + 4096));
        CHECK_HIP(hipMemcpy(d_q8, q8.data(), q8_bytes, hipMemcpyHostToDevice));
        benches << (first_bench ? "" : ",") << "\n  {\"tensor\": \"" << t.name << "\", \"m\": " << t.rows
                << ", \"k\": " << t.cols << ", \"batch\": " << batch << ", \"gflop\": " << flop / 1e9;
        first_bench = false;
        std::vector<std::string> names;
        std::vector<std::function<void()>> fns;
        const auto add = [&](std::string name, std::function<void()> fn) {
          names.push_back(std::move(name));
          fns.push_back(std::move(fn));
        };
        add("q8_0_dense_halfplan", [&] {
          (void)rocm::DenseF16Gemm(d_q8, d_x, d_ref, batch, t.rows, t.cols, nullptr,
                                   HalfPlan(t.rows, t.cols));
        });
        for (const PlanName& p : kPlans) {
          add(std::string("nvfp4_") + p.name, [&, p] {
            (void)rocm::Nvfp4F16Gemm(d_packed, d_scale, d_rs, d_x, d_out, batch, t.rows, t.cols,
                                     nullptr, p.plan);
          });
        }
        add("f16_unquantized_wide128", [&] {
          (void)rocm::UnquantizedF16Gemm(d_w16, d_x, d_ref, batch, t.rows, t.cols, nullptr, 128);
        });
        std::size_t q8_geglu = 0;
        if (t.geglu) {
          q8_geglu = names.size();
          add("q8_0_dense_geglu", [&] {
            (void)rocm::DenseF16GeGluGemm(d_q8, d_x, d_ref_h, batch, t.rows, t.cols, nullptr);
          });
          for (const PlanName& p : kGeGluPlans) {
            add(std::string("nvfp4_geglu_") + p.name, [&, p] {
              (void)rocm::Nvfp4F16GeGluGemm(d_packed, d_scale, d_rs, d_x, d_out_h, batch, t.rows,
                                            t.cols, nullptr, p.plan);
            });
          }
          add("nvfp4_rows256_tokens128_t512_walk7_plus_geglu_pass", [&] {
            (void)rocm::Nvfp4F16Gemm(d_packed, d_scale, d_rs, d_x, d_out, batch, t.rows, t.cols,
                                     nullptr, rocm::Nvfp4Plan::kRows256Tokens128Walk7);
            RefGeGluKernel<<<Blocks(batch * t.rows / 2), 256>>>(
                d_out, d_out_h, static_cast<std::uint32_t>(t.rows / 2), batch * t.rows / 2);
          });
          add("f16_dense_geglu", [&] {
            (void)rocm::DenseF16GeGluGemm(d_w16, d_x, d_ref_h, batch, t.rows, t.cols, nullptr, false,
                                          true);
          });
        }
        const std::vector<Timed> timed = TimeInterleaved(fns);
        for (std::size_t c = 0; c < names.size(); ++c) {
          const bool geglu_side = t.geglu && c >= q8_geglu;
          const Timed& base = timed[geglu_side ? q8_geglu : 0];
          std::vector<double> ratio;
          for (std::size_t r = 0; r < timed[c].ms.size(); ++r) {
            ratio.push_back(base.ms[r] / timed[c].ms[r]);
          }
          std::sort(ratio.begin(), ratio.end());
          benches << ", \"" << names[c] << "\": {\"ms\": " << timed[c].median_ms
                  << ", \"tflops\": " << tflops(timed[c].median_ms) << ", \"min_ms\": "
                  << timed[c].min_ms << ", \"tflops_best\": " << tflops(timed[c].min_ms)
                  << ", \"" << (geglu_side ? "vs_q8_0_geglu" : "vs_q8_0") << "_paired_median\": "
                  << ratio[ratio.size() / 2] << ", \"rounds\": " << timed[c].ms.size() << "}";
        }
        benches << "}";
        CHECK_HIP(hipFree(d_q8));
      }
      CHECK_HIP(hipFree(d_packed));
      CHECK_HIP(hipFree(d_scale));
      CHECK_HIP(hipFree(d_rs));
      CHECK_HIP(hipFree(d_w16));
      std::fprintf(stderr, "%s done\n", t.name.c_str());
    }
    checks << "\n]";
    benches << "\n]";
    const double seconds =
        std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
    std::ofstream out(out_path);
    out << "{\n\"test\": \"nvfp4_gemm_test\",\n\"status\": \"" << (all_ok ? "passed" : "failed")
        << "\",\n\"device\": \"" << prop.gcnArchName << "\",\n\"cus\": " << prop.multiProcessorCount
        << ",\n\"reference\": \"UnquantizedF16Gemm over host-decoded binary16 E2M1 x E4M3FN, then FP32 "
           "row x (1 / weight_global_scale); GeGLU: kernels.hip.cpp GeGluValue + HalfOf\",\n\"checks\": "
        << checks.str() << ",\n\"bench\": " << benches.str() << ",\n\"seconds\": " << seconds << "\n}\n";
    if (!out) throw std::runtime_error("cannot write " + out_path);
    std::fprintf(stderr, "status %s\n", all_ok ? "passed" : "failed");
    return all_ok ? 0 : 1;
  } catch (const std::exception& e) {
    std::fprintf(stderr, "nvfp4_gemm_test: %s\n", e.what());
    return 2;
  }
}
