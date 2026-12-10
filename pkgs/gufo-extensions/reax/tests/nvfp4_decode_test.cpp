// REAX E2: host decode of Karpo's compressed-tensors NVFP4 projections.
//
// Streams every `*.weight_packed` / `*.weight_scale` pair of a REAX-1.4
// part-karpo directory through a host decode with the release's
// engine/nv4_ct.py semantics (Nvfp4Linear.dequant: E2M1[code & 7] times -1
// for code >= 8, times the E4M3FN block scale, times wg0 = 1 / weight_global_
// scale, all in FP32), rounds to BF16 (round to nearest even, as torch's
// .to(torch.bfloat16)) and compares the SHA-256 of each row-major BF16
// tensor with the hash O2 recorded from the upstream module
// (evidence/gpu/o2-karpo-converter-equivalence.json, tensors.projections[*]
// .bf16_sha256). It also reports the E4M3FN scale-byte classes the packed
// GEMM relies on (no NaN encodings) and the device bytes DeviceModel's
// NVFP4 upload allocates for the whole member.
//
// `--extract DIR LAYERS` additionally writes the raw packed and scale bytes
// of the listed layers (comma separated) and a manifest for
// tests/gpu/nvfp4_gemm_test.hip.cpp.
//
// Self-contained (no Gufo, no third-party code); build with any C++20
// compiler, without fast-math:
//   c++ -std=c++20 -O2 -fno-fast-math -ffp-contract=off -pthread
//       tests/nvfp4_decode_test.cpp -o nvfp4_decode_test
// Fixture run (no model files; what ctest reax.nvfp4_decode runs):
//   nvfp4_decode_test --selftest SCRATCH_DIR
// decodes a synthetic one-row projection whose E2M1 codes, E4M3FN block scales
// and global scale are chosen so every expected BF16 value is exact, checks
// the scale and rounding helpers on known values, and compares the SHA-256.
// Run: nvfp4_decode_test <part-karpo> <o2-equivalence.json> [--threads N]
//        [--json OUT] [--limit N] [--extract DIR 0,29,59]
// Exit 0 only when every recorded projection hash matches.
#include <fcntl.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <bit>
#include <cctype>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <limits>
#include <fstream>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>
#include <tuple>
#include <utility>
#include <vector>

namespace {

// ---------------------------------------------------------------- JSON --
struct Json {
  enum class Kind { kNull, kBool, kNumber, kString, kArray, kObject };
  Kind kind{Kind::kNull};
  bool boolean{false};
  std::string text;  // string value, or a number's literal
  std::vector<Json> array;
  std::vector<std::pair<std::string, Json>> object;

  const Json* Find(std::string_view key) const {
    for (const auto& [k, v] : object) {
      if (k == key) return &v;
    }
    return nullptr;
  }
  const Json& At(std::string_view key) const {
    const Json* v = Find(key);
    if (v == nullptr) throw std::runtime_error("missing JSON key " + std::string(key));
    return *v;
  }
  std::uint64_t U64() const {
    if (kind != Kind::kNumber || text.empty() ||
        text.find_first_not_of("0123456789") != std::string::npos) {
      throw std::runtime_error("expected a nonnegative integer, got " + text);
    }
    return std::stoull(text);
  }
};

class JsonParser {
 public:
  explicit JsonParser(std::string_view s) : s_(s) {}
  Json Parse() {
    Json v = Value(0);
    Ws();
    if (i_ != s_.size()) Error("trailing bytes");
    return v;
  }

 private:
  [[noreturn]] void Error(const char* what) const {
    throw std::runtime_error(std::string("JSON: ") + what + " at byte " + std::to_string(i_));
  }
  void Ws() {
    while (i_ < s_.size() && (s_[i_] == ' ' || s_[i_] == '\n' || s_[i_] == '\r' || s_[i_] == '\t')) ++i_;
  }
  char Peek() {
    Ws();
    if (i_ >= s_.size()) Error("unexpected end");
    return s_[i_];
  }
  void Expect(char c) {
    if (Peek() != c) Error("unexpected character");
    ++i_;
  }
  static void Utf8(std::string& out, std::uint32_t cp) {
    if (cp < 0x80) {
      out += static_cast<char>(cp);
    } else if (cp < 0x800) {
      out += static_cast<char>(0xC0 | (cp >> 6));
      out += static_cast<char>(0x80 | (cp & 0x3F));
    } else if (cp < 0x10000) {
      out += static_cast<char>(0xE0 | (cp >> 12));
      out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
      out += static_cast<char>(0x80 | (cp & 0x3F));
    } else {
      out += static_cast<char>(0xF0 | (cp >> 18));
      out += static_cast<char>(0x80 | ((cp >> 12) & 0x3F));
      out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
      out += static_cast<char>(0x80 | (cp & 0x3F));
    }
  }
  std::uint32_t Hex4() {
    if (i_ + 4 > s_.size()) Error("short \\u escape");
    std::uint32_t v = 0;
    for (int n = 0; n < 4; ++n) {
      const char c = s_[i_++];
      v <<= 4;
      if (c >= '0' && c <= '9') v |= static_cast<std::uint32_t>(c - '0');
      else if (c >= 'a' && c <= 'f') v |= static_cast<std::uint32_t>(c - 'a' + 10);
      else if (c >= 'A' && c <= 'F') v |= static_cast<std::uint32_t>(c - 'A' + 10);
      else Error("bad \\u escape");
    }
    return v;
  }
  std::string String() {
    Expect('"');
    std::string out;
    while (true) {
      if (i_ >= s_.size()) Error("unterminated string");
      const char c = s_[i_++];
      if (c == '"') return out;
      if (static_cast<unsigned char>(c) < 0x20) Error("control character in string");
      if (c != '\\') {
        out += c;
        continue;
      }
      if (i_ >= s_.size()) Error("unterminated escape");
      const char e = s_[i_++];
      switch (e) {
        case '"': out += '"'; break;
        case '\\': out += '\\'; break;
        case '/': out += '/'; break;
        case 'b': out += '\b'; break;
        case 'f': out += '\f'; break;
        case 'n': out += '\n'; break;
        case 'r': out += '\r'; break;
        case 't': out += '\t'; break;
        case 'u': {
          std::uint32_t cp = Hex4();
          if (cp >= 0xD800 && cp < 0xDC00) {
            if (i_ + 2 > s_.size() || s_[i_] != '\\' || s_[i_ + 1] != 'u') Error("lone surrogate");
            i_ += 2;
            const std::uint32_t lo = Hex4();
            if (lo < 0xDC00 || lo >= 0xE000) Error("bad surrogate pair");
            cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
          }
          Utf8(out, cp);
          break;
        }
        default: Error("bad escape");
      }
    }
  }
  Json Value(int depth) {
    if (depth > 64) Error("nesting too deep");
    Json v;
    const char c = Peek();
    if (c == '{') {
      ++i_;
      v.kind = Json::Kind::kObject;
      if (Peek() == '}') { ++i_; return v; }
      while (true) {
        std::string key = String();
        Expect(':');
        v.object.emplace_back(std::move(key), Value(depth + 1));
        if (Peek() == ',') { ++i_; continue; }
        Expect('}');
        return v;
      }
    }
    if (c == '[') {
      ++i_;
      v.kind = Json::Kind::kArray;
      if (Peek() == ']') { ++i_; return v; }
      while (true) {
        v.array.push_back(Value(depth + 1));
        if (Peek() == ',') { ++i_; continue; }
        Expect(']');
        return v;
      }
    }
    if (c == '"') {
      v.kind = Json::Kind::kString;
      v.text = String();
      return v;
    }
    for (std::string_view lit : {"true", "false", "null"}) {
      if (s_.substr(i_, lit.size()) == lit) {
        i_ += lit.size();
        v.kind = lit == "null" ? Json::Kind::kNull : Json::Kind::kBool;
        v.boolean = lit == "true";
        return v;
      }
    }
    const std::size_t start = i_;
    while (i_ < s_.size() && (std::isdigit(static_cast<unsigned char>(s_[i_])) || s_[i_] == '-' ||
                              s_[i_] == '+' || s_[i_] == '.' || s_[i_] == 'e' || s_[i_] == 'E')) {
      ++i_;
    }
    if (start == i_) Error("unexpected character");
    v.kind = Json::Kind::kNumber;
    v.text = std::string(s_.substr(start, i_ - start));
    return v;
  }

  std::string_view s_;
  std::size_t i_{0};
};

// ------------------------------------------------------------- SHA-256 --
class Sha256 {
 public:
  Sha256() { Reset(); }
  void Reset() {
    static constexpr std::uint32_t kInit[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                                               0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    std::memcpy(h_, kInit, sizeof(h_));
    length_ = 0;
    fill_ = 0;
  }
  void Update(const void* data, std::size_t size) {
    const auto* p = static_cast<const std::uint8_t*>(data);
    length_ += size;
    if (fill_ != 0) {
      const std::size_t take = std::min(size, std::size_t{64} - fill_);
      std::memcpy(block_ + fill_, p, take);
      fill_ += take;
      p += take;
      size -= take;
      if (fill_ == 64) {
        Compress(block_);
        fill_ = 0;
      }
    }
    while (size >= 64) {
      Compress(p);
      p += 64;
      size -= 64;
    }
    if (size != 0) {
      std::memcpy(block_, p, size);
      fill_ = size;
    }
  }
  std::string Hex() {
    const std::uint64_t bits = length_ * 8;
    const std::uint8_t pad = 0x80;
    Update(&pad, 1);
    const std::uint8_t zero = 0;
    while (fill_ != 56) Update(&zero, 1);
    std::uint8_t len[8];
    for (int i = 0; i < 8; ++i) len[i] = static_cast<std::uint8_t>(bits >> (56 - 8 * i));
    Update(len, 8);
    static constexpr char kHex[] = "0123456789abcdef";
    std::string out;
    for (std::uint32_t w : h_) {
      for (int i = 3; i >= 0; --i) {
        const auto b = static_cast<std::uint8_t>(w >> (8 * i));
        out += kHex[b >> 4];
        out += kHex[b & 15];
      }
    }
    return out;
  }

 private:
  static std::uint32_t Rotr(std::uint32_t x, int n) { return (x >> n) | (x << (32 - n)); }
  void Compress(const std::uint8_t* b) {
    static constexpr std::uint32_t k[64] = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
    std::uint32_t w[64];
    for (int i = 0; i < 16; ++i) {
      w[i] = (std::uint32_t{b[4 * i]} << 24) | (std::uint32_t{b[4 * i + 1]} << 16) |
             (std::uint32_t{b[4 * i + 2]} << 8) | std::uint32_t{b[4 * i + 3]};
    }
    for (int i = 16; i < 64; ++i) {
      const std::uint32_t s0 = Rotr(w[i - 15], 7) ^ Rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
      const std::uint32_t s1 = Rotr(w[i - 2], 17) ^ Rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
      w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    std::uint32_t a = h_[0], bb = h_[1], c = h_[2], d = h_[3], e = h_[4], f = h_[5], g = h_[6], h = h_[7];
    for (int i = 0; i < 64; ++i) {
      const std::uint32_t t1 = h + (Rotr(e, 6) ^ Rotr(e, 11) ^ Rotr(e, 25)) + ((e & f) ^ (~e & g)) + k[i] + w[i];
      const std::uint32_t t2 = (Rotr(a, 2) ^ Rotr(a, 13) ^ Rotr(a, 22)) + ((a & bb) ^ (a & c) ^ (bb & c));
      h = g;
      g = f;
      f = e;
      e = d + t1;
      d = c;
      c = bb;
      bb = a;
      a = t1 + t2;
    }
    h_[0] += a; h_[1] += bb; h_[2] += c; h_[3] += d;
    h_[4] += e; h_[5] += f; h_[6] += g; h_[7] += h;
  }

  std::uint32_t h_[8];
  std::uint8_t block_[64];
  std::uint64_t length_{0};
  std::size_t fill_{0};
};

// --------------------------------------------------------- safetensors --
struct TensorInfo {
  std::string dtype;
  std::vector<std::uint64_t> shape;
  std::uint64_t begin{0};  // absolute file offsets
  std::uint64_t end{0};
  std::string file;
};

class File {
 public:
  explicit File(const std::string& path) : fd_(::open(path.c_str(), O_RDONLY | O_CLOEXEC)) {
    if (fd_ < 0) throw std::runtime_error("cannot open " + path);
  }
  ~File() {
    if (fd_ >= 0) ::close(fd_);
  }
  File(const File&) = delete;
  File& operator=(const File&) = delete;
  void Read(std::uint64_t offset, void* out, std::size_t size) const {
    auto* p = static_cast<std::uint8_t*>(out);
    while (size != 0) {
      const ssize_t n = ::pread(fd_, p, size, static_cast<off_t>(offset));
      if (n <= 0) throw std::runtime_error("short read");
      p += n;
      offset += static_cast<std::uint64_t>(n);
      size -= static_cast<std::size_t>(n);
    }
  }
  std::uint64_t Size() const {
    const off_t end = ::lseek(fd_, 0, SEEK_END);
    if (end < 0) throw std::runtime_error("cannot size file");
    return static_cast<std::uint64_t>(end);
  }

 private:
  int fd_;
};

std::map<std::string, TensorInfo> ReadSafetensors(const std::filesystem::path& path) {
  File f(path.string());
  const std::uint64_t size = f.Size();
  std::uint64_t header_len = 0;
  if (size < 8) throw std::runtime_error(path.string() + ": too short");
  std::uint8_t len[8];
  f.Read(0, len, 8);
  for (int i = 7; i >= 0; --i) header_len = (header_len << 8) | len[i];
  if (header_len > (std::uint64_t{64} << 20) || 8 + header_len > size) {
    throw std::runtime_error(path.string() + ": bad header length");
  }
  std::string text(header_len, '\0');
  f.Read(8, text.data(), header_len);
  const Json header = JsonParser(text).Parse();
  if (header.kind != Json::Kind::kObject) throw std::runtime_error("header is not an object");
  const std::uint64_t base = 8 + header_len;
  std::map<std::string, TensorInfo> out;
  for (const auto& [name, entry] : header.object) {
    if (name == "__metadata__") continue;
    TensorInfo t;
    t.dtype = entry.At("dtype").text;
    for (const Json& d : entry.At("shape").array) t.shape.push_back(d.U64());
    const Json& offsets = entry.At("data_offsets");
    if (offsets.array.size() != 2) throw std::runtime_error(name + ": bad data_offsets");
    t.begin = base + offsets.array[0].U64();
    t.end = base + offsets.array[1].U64();
    if (t.end < t.begin || t.end > size) throw std::runtime_error(name + ": extent outside the file");
    t.file = path.string();
    out.emplace(name, std::move(t));
  }
  return out;
}

// -------------------------------------------------------------- decode --
float E4m3fn(std::uint8_t b) {
  const int e = (b >> 3) & 15;
  const int m = b & 7;
  float v;
  if (e == 15 && m == 7) {
    v = std::numeric_limits<float>::quiet_NaN();
  } else if (e == 0) {
    v = std::ldexp(static_cast<float>(m), -9);
  } else {
    v = std::ldexp(1.0F + static_cast<float>(m) / 8.0F, e - 7);
  }
  return (b & 0x80) != 0 ? -v : v;
}

std::uint16_t Bf16Rne(float f) {
  const std::uint32_t u = std::bit_cast<std::uint32_t>(f);
  if ((u & 0x7FFFFFFFU) > 0x7F800000U) return 0x7FC0;
  return static_cast<std::uint16_t>((u + 0x7FFFU + ((u >> 16) & 1U)) >> 16);
}

float ReadF32Scalar(const TensorInfo& t) {
  if (t.dtype != "F32" || t.end - t.begin != 4) throw std::runtime_error("expected one F32");
  File f(t.file);
  float v;
  f.Read(t.begin, &v, 4);
  return v;
}

struct ScaleStats {
  std::uint64_t bytes{0}, zero{0}, subnormal{0}, sign{0}, nan{0};
  void Add(const ScaleStats& o) {
    bytes += o.bytes; zero += o.zero; subnormal += o.subnormal; sign += o.sign; nan += o.nan;
  }
};

struct Projection {
  std::string base;  // ...layers.N.self_attn.q_proj.
  std::uint64_t rows{0}, cols{0};
  TensorInfo packed, scale;
  float wgs{0}, igs{0};
  std::string expected;
  std::string got;
  ScaleStats stats;
  double seconds{0};
};

void DecodeProjection(Projection& p) {
  const auto t0 = std::chrono::steady_clock::now();
  const std::uint64_t k = p.cols;
  const float wg0 = 1.0F / p.wgs;  // nv4_ct.py: wg = 1.0 / wgs.float()
  static constexpr float kE2m1[8] = {0.0F, 0.5F, 1.0F, 1.5F, 2.0F, 3.0F, 4.0F, 6.0F};
  float scale_value[256];
  for (int b = 0; b < 256; ++b) scale_value[b] = E4m3fn(static_cast<std::uint8_t>(b));
  File packed_file(p.packed.file);
  File scale_file(p.scale.file);
  constexpr std::uint64_t kChunk = 256;
  std::vector<std::uint8_t> codes(kChunk * k / 2);
  std::vector<std::uint8_t> scales(kChunk * k / 16);
  std::vector<std::uint16_t> bf16(kChunk * k);
  Sha256 sha;
  for (std::uint64_t r0 = 0; r0 < p.rows; r0 += kChunk) {
    const std::uint64_t n = std::min(kChunk, p.rows - r0);
    packed_file.Read(p.packed.begin + r0 * (k / 2), codes.data(), n * (k / 2));
    scale_file.Read(p.scale.begin + r0 * (k / 16), scales.data(), n * (k / 16));
    for (std::uint64_t i = 0; i < n * (k / 16); ++i) {
      const std::uint8_t b = scales[i];
      p.stats.zero += (b & 0x7F) == 0;
      p.stats.subnormal += ((b >> 3) & 15) == 0 && (b & 7) != 0;
      p.stats.sign += (b & 0x80) != 0;
      p.stats.nan += (b & 0x7F) == 0x7F;
    }
    p.stats.bytes += n * (k / 16);
    for (std::uint64_t r = 0; r < n; ++r) {
      const std::uint8_t* rc = codes.data() + r * (k / 2);
      const std::uint8_t* rs = scales.data() + r * (k / 16);
      std::uint16_t* out = bf16.data() + r * k;
      for (std::uint64_t j = 0; j < k; ++j) {
        const std::uint8_t byte = rc[j / 2];
        const unsigned code = (j & 1) != 0 ? byte >> 4 : byte & 15U;
        const float v = kE2m1[code & 7] * (code >= 8 ? -1.0F : 1.0F);
        const float s = scale_value[rs[j / 16]];
        const float w = (v * s) * wg0;
        out[j] = Bf16Rne(w);
      }
    }
    // Little-endian BF16 bytes, row-major, as torch's int16 view on x86.
    sha.Update(bf16.data(), n * k * sizeof(std::uint16_t));
  }
  p.got = sha.Hex();
  p.seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
}

std::string JsonEscape(std::string_view s) {
  std::string out;
  for (char c : s) {
    if (c == '"' || c == '\\') out += '\\';
    out += c;
  }
  return out;
}

std::string HexFloat(float v) {
  char buf[64];
  std::snprintf(buf, sizeof(buf), "%a", static_cast<double>(v));
  return buf;
}

// Short projection names for the extract manifest.
std::string ShortName(std::string_view base) {
  static const std::pair<std::string_view, std::string_view> kNames[] = {
      {"self_attn.q_proj.", "q"},  {"self_attn.k_proj.", "k"}, {"self_attn.v_proj.", "v"},
      {"self_attn.o_proj.", "o"},  {"mlp.gate_proj.", "gate"},  {"mlp.up_proj.", "up"},
      {"mlp.down_proj.", "down"}};
  for (const auto& [suffix, name] : kNames) {
    if (base.size() >= suffix.size() && base.substr(base.size() - suffix.size()) == suffix) {
      return std::string(name);
    }
  }
  return {};
}

int LayerOf(std::string_view base) {
  const auto at = base.find(".layers.");
  if (at == std::string_view::npos) return -1;
  return std::atoi(std::string(base.substr(at + 8)).c_str());
}

// A synthetic projection through the same decode as the release part.
int SelfTest(const std::filesystem::path& scratch) {
  const auto check = [](bool yes, const char* what) {
    if (!yes) throw std::runtime_error(std::string("selftest: ") + what);
  };
  check(E4m3fn(0x38) == 1.0F && E4m3fn(0x30) == 0.5F && E4m3fn(0x40) == 2.0F &&
            E4m3fn(0x7E) == 448.0F && E4m3fn(0xB8) == -1.0F && E4m3fn(0x01) == std::ldexp(1.0F, -9) &&
            std::isnan(E4m3fn(0x7F)) && E4m3fn(0x00) == 0.0F,
        "E4M3FN values");
  check(Bf16Rne(1.0F) == 0x3F80 && Bf16Rne(std::bit_cast<float>(0x3F808000U)) == 0x3F80 &&
            Bf16Rne(std::bit_cast<float>(0x3F818000U)) == 0x3F82 &&
            Bf16Rne(std::bit_cast<float>(0x3F808001U)) == 0x3F81 &&
            Bf16Rne(std::numeric_limits<float>::quiet_NaN()) == 0x7FC0,
        "BF16 round to nearest even");

  constexpr std::uint64_t kCols = 32;  // two 16-element blocks
  std::vector<std::uint8_t> packed(kCols / 2);
  for (std::size_t i = 0; i < packed.size(); ++i)
    packed[i] = static_cast<std::uint8_t>(((2 * i) % 16) | (((2 * i + 1) % 16) << 4));
  const std::uint8_t scales[2] = {0x38, 0x40};  // 1.0 and 2.0
  std::filesystem::create_directories(scratch);
  const auto packed_path = scratch / "packed.bin";
  const auto scale_path = scratch / "scale.bin";
  {
    std::ofstream(packed_path, std::ios::binary)
        .write(reinterpret_cast<const char*>(packed.data()), static_cast<std::streamsize>(packed.size()));
    std::ofstream(scale_path, std::ios::binary)
        .write(reinterpret_cast<const char*>(scales), sizeof(scales));
  }
  Projection p;
  p.base = "selftest.";
  p.rows = 1;
  p.cols = kCols;
  p.packed = {"U8", {1, kCols / 2}, 0, kCols / 2, packed_path.string()};
  p.scale = {"F8_E4M3", {1, 2}, 0, 2, scale_path.string()};
  p.wgs = 0.5F;  // wg0 = 2
  DecodeProjection(p);

  // Expected: E2M1 value x block scale x 2, written out from the format.
  static constexpr float kValue[8] = {0.0F, 0.5F, 1.0F, 1.5F, 2.0F, 3.0F, 4.0F, 6.0F};
  std::vector<std::uint16_t> expected(kCols);
  for (std::uint64_t j = 0; j < kCols; ++j) {
    const unsigned code = static_cast<unsigned>(j % 16);
    const float magnitude = kValue[code & 7U] * (j < 16 ? 1.0F : 2.0F) * 2.0F;
    const float v = code >= 8 ? -magnitude : magnitude;
    expected[j] = static_cast<std::uint16_t>(std::bit_cast<std::uint32_t>(v) >> 16);  // exact in BF16
  }
  Sha256 sha;
  sha.Update(expected.data(), expected.size() * sizeof(std::uint16_t));
  check(p.got == sha.Hex(), "decoded projection hash");
  check(p.stats.bytes == 2 && p.stats.nan == 0 && p.stats.zero == 0, "scale statistics");
  std::filesystem::remove(packed_path);
  std::filesystem::remove(scale_path);
  std::printf("nvfp4_decode_test selftest: ok\n");
  return 0;
}

}  // namespace

int main(int argc, char** argv) {
  try {
    if (argc == 3 && std::string_view(argv[1]) == "--selftest") return SelfTest(argv[2]);
    if (argc < 3) {
      std::fprintf(stderr,
                   "usage: %s <part-karpo> <o2-equivalence.json> [--threads N] [--json OUT] "
                   "[--limit N] [--extract DIR LAYERS]\n",
                   argv[0]);
      return 2;
    }
    const std::filesystem::path root = argv[1];
    const std::string evidence_path = argv[2];
    unsigned threads = 8;
    std::string json_out;
    std::size_t limit = 0;
    std::string extract_dir;
    std::set<int> extract_layers;
    for (int i = 3; i < argc; ++i) {
      const std::string_view a = argv[i];
      if (a == "--threads" && i + 1 < argc) {
        threads = static_cast<unsigned>(std::max(1, std::atoi(argv[++i])));
      } else if (a == "--json" && i + 1 < argc) {
        json_out = argv[++i];
      } else if (a == "--limit" && i + 1 < argc) {
        limit = static_cast<std::size_t>(std::atoll(argv[++i]));
      } else if (a == "--extract" && i + 2 < argc) {
        extract_dir = argv[++i];
        std::stringstream layers(argv[++i]);
        for (std::string item; std::getline(layers, item, ',');) extract_layers.insert(std::stoi(item));
      } else {
        throw std::runtime_error("unknown argument " + std::string(a));
      }
    }
    const auto started = std::chrono::steady_clock::now();

    // Every shard in the directory (index-independent: the headers are the
    // authority for extents).
    std::map<std::string, TensorInfo> tensors;
    std::vector<std::string> shards;
    for (const auto& entry : std::filesystem::directory_iterator(root)) {
      const std::string name = entry.path().filename().string();
      if (entry.is_regular_file() && name.size() > 12 &&
          name.substr(name.size() - 12) == ".safetensors" && name.rfind("model-", 0) == 0) {
        shards.push_back(entry.path().string());
      }
    }
    std::sort(shards.begin(), shards.end());
    if (shards.empty()) throw std::runtime_error("no model-*.safetensors under " + root.string());
    for (const auto& shard : shards) {
      for (auto& [name, info] : ReadSafetensors(shard)) {
        if (!tensors.emplace(name, info).second) throw std::runtime_error("duplicate tensor " + name);
      }
    }

    // Recorded hashes.
    std::string evidence_text;
    {
      std::ifstream in(evidence_path, std::ios::binary);
      if (!in) throw std::runtime_error("cannot read " + evidence_path);
      std::stringstream ss;
      ss << in.rdbuf();
      evidence_text = ss.str();
    }
    const Json evidence = JsonParser(evidence_text).Parse();
    std::map<std::string, std::string> recorded;  // base -> sha
    for (const Json& rec : evidence.At("tensors").At("projections").array) {
      std::string source = rec.At("source").text;
      const std::string suffix = "weight_packed";
      if (source.size() < suffix.size() || source.substr(source.size() - suffix.size()) != suffix) {
        throw std::runtime_error("unexpected source " + source);
      }
      recorded.emplace(source.substr(0, source.size() - suffix.size()), rec.At("bf16_sha256").text);
    }

    std::vector<Projection> projections;
    for (const auto& [name, info] : tensors) {
      const std::string suffix = "weight_packed";
      if (name.size() < suffix.size() || name.substr(name.size() - suffix.size()) != suffix) continue;
      Projection p;
      p.base = name.substr(0, name.size() - suffix.size());
      p.packed = info;
      const auto need = [&](const std::string& s) -> const TensorInfo& {
        const auto it = tensors.find(p.base + s);
        if (it == tensors.end()) throw std::runtime_error("missing " + p.base + s);
        return it->second;
      };
      p.scale = need("weight_scale");
      p.wgs = ReadF32Scalar(need("weight_global_scale"));
      p.igs = ReadF32Scalar(need("input_global_scale"));
      if (info.dtype != "U8" || p.scale.dtype != "F8_E4M3" || info.shape.size() != 2 ||
          p.scale.shape.size() != 2) {
        throw std::runtime_error(p.base + ": unexpected dtype or rank");
      }
      p.rows = info.shape[0];
      p.cols = info.shape[1] * 2;
      if (p.cols % 32 != 0 || p.scale.shape[0] != p.rows || p.scale.shape[1] != p.cols / 16 ||
          info.end - info.begin != p.rows * p.cols / 2 || p.scale.end - p.scale.begin != p.rows * p.cols / 16) {
        throw std::runtime_error(p.base + ": inconsistent NVFP4 shapes");
      }
      const auto it = recorded.find(p.base);
      if (it != recorded.end()) p.expected = it->second;
      projections.push_back(std::move(p));
    }
    const std::size_t total = projections.size();
    std::vector<std::size_t> order(total);
    for (std::size_t i = 0; i < total; ++i) order[i] = i;
    const std::size_t run = limit != 0 ? std::min(limit, total) : total;

    // Decode and hash, projections in parallel.
    std::atomic<std::size_t> next{0};
    std::mutex log_mutex;
    std::vector<std::thread> pool;
    std::string thread_error;
    for (unsigned t = 0; t < threads; ++t) {
      pool.emplace_back([&] {
        try {
          for (std::size_t i = next++; i < run; i = next++) {
            DecodeProjection(projections[i]);
            std::lock_guard<std::mutex> lock(log_mutex);
            std::fprintf(stderr, "%zu/%zu %s %s %.1fs\n", i + 1, run, projections[i].base.c_str(),
                         projections[i].got == projections[i].expected ? "match" : "MISMATCH",
                         projections[i].seconds);
          }
        } catch (const std::exception& e) {
          std::lock_guard<std::mutex> lock(log_mutex);
          thread_error = e.what();
          next = run;
        }
      });
    }
    for (auto& th : pool) th.join();
    if (!thread_error.empty()) throw std::runtime_error(thread_error);

    std::size_t matched = 0, missing = 0;
    std::vector<std::string> mismatched;
    ScaleStats stats;
    std::uint64_t values = 0;
    for (std::size_t i = 0; i < run; ++i) {
      const Projection& p = projections[i];
      stats.Add(p.stats);
      values += p.rows * p.cols;
      if (p.expected.empty()) {
        ++missing;
      } else if (p.got == p.expected) {
        ++matched;
      } else {
        mismatched.push_back(p.base);
      }
    }

    // DeviceModel's NVFP4 upload: one allocation per projection tensor or
    // fused group (q|k|v or q|k, gate|up): packed + scales, the row scales
    // at the next 256-byte boundary, plus the uploader's 4096-byte tail.
    constexpr std::uint64_t kTail = 4096;
    std::map<std::string, std::vector<const Projection*>> layers;  // layer prefix -> projections
    for (const Projection& p : projections) {
      const auto at = p.base.find(".layers.");
      const auto end = p.base.find('.', at + 8);
      layers[p.base.substr(0, end + 1)].push_back(&p);
    }
    std::uint64_t proj_alloc = 0;
    const auto group_bytes = [&](const std::vector<const Projection*>& g) {
      std::uint64_t rows = 0;
      for (const Projection* p : g) rows += p->rows;
      const std::uint64_t cols = g.front()->cols;
      const std::uint64_t scale_at = rows * cols / 2;
      const std::uint64_t rs_at = (scale_at + rows * cols / 16 + 255) / 256 * 256;
      return rs_at + rows * 4 + kTail;
    };
    for (const auto& [prefix, list] : layers) {
      std::map<std::string, const Projection*> by;
      for (const Projection* p : list) by[ShortName(p->base)] = p;
      std::vector<const Projection*> qkv{by.at("q"), by.at("k")};
      if (by.count("v") != 0) qkv.push_back(by.at("v"));
      proj_alloc += group_bytes(qkv);
      proj_alloc += group_bytes({by.at("o")});
      proj_alloc += group_bytes({by.at("gate"), by.at("up")});
      proj_alloc += group_bytes({by.at("down")});
    }
    // The rest of the resident member as the donor uploads it: the BF16
    // token embedding (tied output), norm vectors widened to F32, the
    // global-layer rope divisors.
    std::uint64_t other_alloc = 0;
    for (const auto& [name, info] : tensors) {
      if (name.find("language_model.") == std::string::npos) continue;
      if (name.find("weight_packed") != std::string::npos || name.find("weight_scale") != std::string::npos ||
          name.find("global_scale") != std::string::npos || name.find("layer_scalar") != std::string::npos) {
        continue;
      }
      std::uint64_t n = 1;
      for (auto d : info.shape) n *= d;
      if (name.find("embed_tokens") != std::string::npos) {
        other_alloc += n * 2 + kTail;
      } else {
        other_alloc += n * 4 + kTail;
      }
    }
    other_alloc += 256 * 4 + kTail;  // rope factors [head_dim_global / 2]

    // Extract the requested layers for the GPU test.
    std::size_t extracted = 0;
    if (!extract_dir.empty()) {
      std::filesystem::create_directories(extract_dir);
      std::ofstream manifest(std::filesystem::path(extract_dir) / "manifest.tsv");
      for (const Projection& p : projections) {
        const int layer = LayerOf(p.base);
        if (extract_layers.count(layer) == 0) continue;
        const std::string stem = "L" + std::to_string(layer) + "." + ShortName(p.base);
        for (const auto& [suffix, info, bytes] :
             {std::tuple{".packed", &p.packed, p.rows * p.cols / 2},
              std::tuple{".scale", &p.scale, p.rows * p.cols / 16}}) {
          std::vector<std::uint8_t> buf(bytes);
          File(info->file).Read(info->begin, buf.data(), bytes);
          std::ofstream out(std::filesystem::path(extract_dir) / (stem + suffix), std::ios::binary);
          out.write(reinterpret_cast<const char*>(buf.data()), static_cast<std::streamsize>(bytes));
          if (!out) throw std::runtime_error("cannot write " + stem + suffix);
        }
        manifest << layer << '\t' << ShortName(p.base) << '\t' << p.rows << '\t' << p.cols << '\t'
                 << HexFloat(p.wgs) << '\t' << HexFloat(p.igs) << '\n';
        ++extracted;
      }
      if (!manifest) throw std::runtime_error("cannot write the manifest");
    }

    const double seconds =
        std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
    const bool passed = run == total && matched == total && mismatched.empty() && missing == 0 &&
                        recorded.size() == total && stats.nan == 0;
    std::ostringstream js;
    js << "{\n  \"test\": \"nvfp4_decode_test\",\n  \"status\": \"" << (passed ? "passed" : "failed")
       << "\",\n  \"semantics\": \"engine/nv4_ct.py Nvfp4Linear.dequant in FP32 ((E2M1 * sign) * E4M3FN) * "
          "(1 / weight_global_scale), BF16 round-to-nearest-even, SHA-256 of row-major little-endian BF16\",\n"
       << "  \"part\": \"" << JsonEscape(root.string()) << "\",\n"
       << "  \"evidence\": \"" << JsonEscape(evidence_path) << "\",\n"
       << "  \"projections_total\": " << total << ",\n  \"projections_run\": " << run
       << ",\n  \"recorded_hashes\": " << recorded.size() << ",\n  \"matched\": " << matched
       << ",\n  \"missing_record\": " << missing << ",\n  \"values_decoded\": " << values
       << ",\n  \"mismatched\": [";
    for (std::size_t i = 0; i < mismatched.size(); ++i) {
      js << (i ? ", " : "") << '"' << JsonEscape(mismatched[i]) << '"';
    }
    js << "],\n  \"scale_bytes\": {\"total\": " << stats.bytes << ", \"zero\": " << stats.zero
       << ", \"subnormal\": " << stats.subnormal << ", \"sign_bit\": " << stats.sign
       << ", \"nan\": " << stats.nan << "},\n"
       << "  \"device_bytes\": {\"projections\": " << proj_alloc << ", \"other\": " << other_alloc
       << ", \"total\": " << proj_alloc + other_alloc << ", \"total_gib\": "
       << static_cast<double>(proj_alloc + other_alloc) / 1073741824.0 << "},\n"
       << "  \"extracted_projections\": " << extracted << ",\n  \"threads\": " << threads
       << ",\n  \"seconds\": " << seconds << "\n}\n";
    std::fputs(js.str().c_str(), stdout);
    if (!json_out.empty()) {
      std::ofstream out(json_out);
      out << js.str();
    }
    return passed || (limit != 0 && mismatched.empty()) ? 0 : 1;
  } catch (const std::exception& e) {
    std::fprintf(stderr, "nvfp4_decode_test: %s\n", e.what());
    return 2;
  }
}
