// DFlash2 graph/cache contract adapted from MIT vibevoice.c998aafe6; native
// BF16 hipBLASLt/HIP execution reuses this bundle's Gufo-derived primitives.
#include "../dflash_model.hpp"
#include "audio_ops.hpp"
#include "blas.hpp"
#include "dflash.hpp"
#include "dflash_ops.hpp"
#include "text_ops.hpp"

namespace gufo::models::vibevoice::hip {
namespace {
constexpr std::size_t H = kHidden, I = dflash::kDraftIntermediate,
                      B = dflash::kBlock, V = dflash::kDraftVocabulary,
                      N = dflash::kDraftLayers, batch = 512;
struct Layer {
  const void *q, *k, *v, *o, *gate, *up, *down, *attention_conv, *mlp_conv,
      *attention_base, *mlp_base;
  const float *norm, *post, *qn, *kn;
};
std::string Name(std::size_t i, const char* suffix) {
  return "layers." + std::to_string(i) + "." + suffix;
}
std::size_t Capacity(std::size_t capacity) {
  if (capacity < B || capacity > 131072)
    throw std::invalid_argument("DFlash2 capacity must be8..131072");
  return capacity;
}
}  // namespace
struct DFlash::Impl {
  Impl(std::shared_ptr<DeviceWeights> t, std::shared_ptr<DeviceWeights> d,
       std::size_t capacity)
      : target(std::move(t)),
        draft(std::move(d)),
        capacity(Capacity(capacity)),
        taps(batch * 5 * H),
        context(batch * H),
        scratch(batch * H),
        key(batch * 512),
        value(batch * 512),
        key_cache(N * 512 * capacity),
        value_cache(N * 512 * capacity),
        hidden(B * H),
        q(B * H),
        projected(B * H),
        dynamic(B * 896),
        conv(B * H),
        gate(B * I),
        up(B * I),
        head(V * H),
        logits((B - 1) * V),
        hp((B - 1) * 256),
        vocabulary(V),
        ids(B),
        proposals(B - 1),
        unary((B - 1) * 16),
        candidates((B - 1) * 16) {
    struct DrainOnExit {
      hipStream_t stream;
      ~DrainOnExit() { (void)hipStreamSynchronize(stream); }
    } drain{stream};
    if (!target || !draft)
      throw std::invalid_argument("DFlash2 requires target and draft weights");
    dflash::ValidateTensors(*draft->files());
    const auto host_vocabulary =
        dflash::ReadVocabulary(draft->files()->Find("draft_vocab"));
    Check(hipMemcpy(vocabulary.get(), host_vocabulary.data(), V * 4,
                    hipMemcpyHostToDevice),
          "upload draft vocabulary");
    embedding =
        target->Bf16("language_model.model.embed_tokens.weight", {152064, H});
    const auto* target_head =
        target->Bf16("language_model.lm_head.weight", {152064, H});
    DFlashGatherHead(target_head, vocabulary.get(), head.get(), stream);
    fc = draft->Bf16("fc.weight", {H, 5 * H});
    hidden_norm = draft->Float("hidden_norm.weight", H);
    norm = draft->Float("norm.weight", H);
    predecessor =
        draft->Bf16("candidate_selector.predecessor_codebook", {152064, 256});
    successor =
        draft->Bf16("candidate_selector.successor_codebook", {152064, 256});
    hidden_projection =
        draft->Bf16("candidate_selector.hidden_projection.weight", {256, H});
    for (std::size_t i = 0; i < N; ++i) {
      Layer layer{};
      layer.q = draft->Bf16(Name(i, "self_attn.q_proj.weight"), {H, H});
      layer.k = draft->Bf16(Name(i, "self_attn.k_proj.weight"), {512, H});
      layer.v = draft->Bf16(Name(i, "self_attn.v_proj.weight"), {512, H});
      layer.o = draft->Bf16(Name(i, "self_attn.o_proj.weight"), {H, H});
      layer.gate = draft->Bf16(Name(i, "mlp.gate_proj.weight"), {I, H});
      layer.up = draft->Bf16(Name(i, "mlp.up_proj.weight"), {I, H});
      layer.down = draft->Bf16(Name(i, "mlp.down_proj.weight"), {H, I});
      layer.norm = draft->Float(Name(i, "input_layernorm.weight"), H);
      layer.post = draft->Float(Name(i, "post_attention_layernorm.weight"), H);
      layer.qn = draft->Float(Name(i, "self_attn.q_norm.weight"), 128);
      layer.kn = draft->Float(Name(i, "self_attn.k_norm.weight"), 128);
      layer.attention_conv = draft->Bf16(
          Name(i, "attention_conv.kernel_projection.weight"), {896, H});
      layer.mlp_conv =
          draft->Bf16(Name(i, "mlp_conv.kernel_projection.weight"), {896, H});
      layer.attention_base =
          draft->Bf16(Name(i, "attention_conv.base_kernel"), {2, 2, H});
      layer.mlp_base = draft->Bf16(Name(i, "mlp_conv.base_kernel"), {2, 2, H});
      layers.push_back(layer);
    }
    Fence({});
  }
  void Stop(const std::function<bool()>& cancelled) {
    if (cancelled && cancelled())
      throw std::runtime_error("DFlash2 execution cancelled");
  }
  ~Impl() { (void)hipStreamSynchronize(stream); }
  void Fence(const std::function<bool()>& cancelled) {
    Check(hipStreamSynchronize(stream), "DFlash2 execution");
    Check(hipGetLastError(), "DFlash2 kernel");
    Stop(cancelled);
  }
  void Gemm(const void* weight, const void* input, float* output,
            std::size_t rows, std::size_t out, std::size_t in) {
    if (!lt.Run(weight, input, output, rows, out, in, stream))
      LaunchGemmBf16(blas, weight, input, output, rows, out, in, stream);
  }
  void Inject(const void* input, std::size_t rows, std::size_t position,
              const std::function<bool()>& cancelled) {
    if (!ready || !input || !rows || rows > batch || position != frontier ||
        rows > capacity - frontier)
      throw std::invalid_argument("DFlash2 context/tap frontier mismatch");
    try {
      Stop(cancelled);
      Gemm(fc, input, context.get(), rows, H, 5 * H);
      LaunchTextRMSNorm(context.get(), hidden_norm, scratch.get(), rows, H,
                        1e-6F, stream);
      for (std::size_t i = 0; i < N; ++i) {
        const auto& layer = layers[i];
        Gemm(layer.k, scratch.get(), key.get(), rows, 512, H);
        Gemm(layer.v, scratch.get(), value.get(), rows, 512, H);
        if (!LaunchTextContextKV(key.get(), value.get(), layer.kn, rows,
                                 position, i, capacity, key_cache.get(),
                                 value_cache.get(), stream))
          throw std::runtime_error("DFlash2 context injection rejected");
        Fence(cancelled);
      }
      frontier += rows;
    } catch (...) {
      ready = false;
      throw;
    }
  }
  void Reset() {
    Fence({});
    frontier = 0;
    pending = false;
    seen = 0;
    ready = true;
  }
  void Capture(std::size_t layer, const float* hidden, std::size_t rows,
               std::size_t position, hipStream_t source_stream, bool defer,
               const std::function<bool()>& cancelled) {
    const auto found = std::find(dflash::kTargetLayers.begin(),
                                 dflash::kTargetLayers.end(), layer);
    if (found == dflash::kTargetLayers.end())
      return;
    const auto slot = std::size_t(found - dflash::kTargetLayers.begin());
    if (!ready || pending || slot != seen || !hidden || !rows || rows > batch ||
        position != frontier || rows > capacity - frontier ||
        (seen && (rows != tap_rows || position != tap_position)))
      throw std::invalid_argument("DFlash2 target taps arrived out of order");
    tap_rows = rows;
    tap_position = position;
    DFlashTap(hidden, taps.get(), rows, slot, source_stream);
    ++seen;
    if (seen == 5) {
      // Initial implementation uses a real stream boundary. It can later be
      // replaced by events after overlap and cancellation are qualified.
      Check(hipStreamSynchronize(source_stream), "finish target tap capture");
      Stop(cancelled);
      pending = true;
      if (!defer)
        CommitCaptured(rows, cancelled);
    }
  }
  void CommitCaptured(std::size_t rows,
                      const std::function<bool()>& cancelled) {
    if (!pending || !rows || rows > tap_rows)
      throw std::invalid_argument(
          "DFlash2 commit exceeds captured target rows");
    Inject(taps.get(), rows, tap_position, cancelled);
    seen = 0;
    pending = false;
  }
  std::vector<std::uint32_t> Propose(std::uint32_t anchor,
                                     const std::function<bool()>& cancelled) {
    if (!ready || pending || seen || anchor >= 152064 ||
        B > capacity - frontier)
      throw std::invalid_argument("DFlash2 proposal context is not ready");
    try {
      Stop(cancelled);
      std::array<std::uint32_t, B> host_ids;
      host_ids.fill(dflash::kMaskToken);
      host_ids[0] = anchor;
      Check(hipMemcpyAsync(ids.get(), host_ids.data(), B * 4,
                           hipMemcpyHostToDevice, stream),
            "upload draft block IDs");
      LaunchTextEmbeddingLookup(embedding, ids.get(), hidden.get(), B, H,
                                stream);
      scores.Reset(B * 28 * (frontier + B));
      for (std::size_t i = 0; i < N; ++i) {
        const auto& layer = layers[i];
        DFlashRMS(hidden.get(), layer.norm, scratch.get(), B, stream);
        Gemm(layer.attention_conv, scratch.get(), dynamic.get(), B, 896, H);
        DFlashConv(scratch.get(), dynamic.get(), layer.attention_base,
                   conv.get(), false, stream);
        Gemm(layer.q, conv.get(), q.get(), B, H, H);
        Gemm(layer.k, conv.get(), key.get(), B, 512, H);
        Gemm(layer.v, conv.get(), value.get(), B, 512, H);
        if (!LaunchTextQkNormRoPE(q.get(), key.get(), value.get(), layer.qn,
                                  layer.kn, B, 28, 4, 128, frontier, 1e6F,
                                  1e-6F, key_cache.get(), value_cache.get(), i,
                                  capacity, stream))
          throw std::runtime_error("DFlash2 block cache append rejected");
        DFlashAttention(q.get(), key_cache.get(), value_cache.get(),
                        scratch.get(), i, frontier, capacity, scores.get(),
                        stream);
        Gemm(layer.o, scratch.get(), projected.get(), B, H, H);
        FloatToBfloat16(projected.get(), scratch.get(), B * H, stream);
        DFlashConv(scratch.get(), dynamic.get(), layer.attention_base,
                   conv.get(), true, stream);
        DFlashResidual(hidden.get(), conv.get(), stream);
        DFlashRMS(hidden.get(), layer.post, scratch.get(), B, stream);
        Gemm(layer.mlp_conv, scratch.get(), dynamic.get(), B, 896, H);
        DFlashConv(scratch.get(), dynamic.get(), layer.mlp_base, conv.get(),
                   false, stream);
        Gemm(layer.gate, conv.get(), gate.get(), B, I, H);
        Gemm(layer.up, conv.get(), up.get(), B, I, H);
        LaunchTextSwiGLU(gate.get(), up.get(), scratch.get(), B * I, stream);
        Gemm(layer.down, scratch.get(), projected.get(), B, H, I);
        FloatToBfloat16(projected.get(), scratch.get(), B * H, stream);
        DFlashConv(scratch.get(), dynamic.get(), layer.mlp_base, conv.get(),
                   true, stream);
        DFlashResidual(hidden.get(), conv.get(), stream);
        Fence(cancelled);
      }
      DFlashRMS(hidden.get(), norm, scratch.get(), B, stream);
      Gemm(head.get(), scratch.get() + H, logits.get(), B - 1, V, H);
      LaunchTextRoundBfloat16(logits.get(), (B - 1) * V, stream);
      Gemm(hidden_projection, scratch.get() + H, hp.get(), B - 1, 256, H);
      DFlashSelect(logits.get(), hp.get(), predecessor, successor,
                   vocabulary.get(), anchor, proposals.get(), unary.get(),
                   candidates.get(), stream);
      std::vector<std::uint32_t> result(B - 1);
      Check(hipMemcpyAsync(result.data(), proposals.get(), result.size() * 4,
                           hipMemcpyDeviceToHost, stream),
            "read draft proposals");
      Fence(cancelled);
      for (auto id : result)
        if (id >= 152064)
          throw std::runtime_error(
              "DFlash2 produced non-finite/invalid proposals");
      return result;
    } catch (...) {
      ready = false;
      throw;
    }
  }
  std::shared_ptr<DeviceWeights> target, draft;
  std::size_t capacity, frontier{0}, tap_rows{0}, tap_position{0}, seen{0};
  bool pending{false}, ready{true};
  Stream stream;
  Blas blas{stream};
  GemmLt lt;
  std::vector<Layer> layers;
  const void *embedding{}, *fc{}, *predecessor{}, *successor{},
      *hidden_projection{};
  const float *hidden_norm{}, *norm{};
  Buffer<hip_bfloat16> taps;
  Buffer<float> context;
  Buffer<hip_bfloat16> scratch;
  Buffer<float> key, value, key_cache, value_cache, hidden, q, projected,
      dynamic;
  Buffer<hip_bfloat16> conv;
  Buffer<float> gate, up;
  Buffer<hip_bfloat16> head;
  Buffer<float> logits, hp, scores;
  Buffer<std::uint32_t> vocabulary, ids, proposals;
  Buffer<float> unary;
  Buffer<std::uint32_t> candidates;
};
DFlash::DFlash(std::shared_ptr<DeviceWeights> target,
               std::shared_ptr<DeviceWeights> draft, std::size_t capacity)
    : impl_(std::make_unique<Impl>(std::move(target), std::move(draft),
                                   capacity)) {}
DFlash::~DFlash() = default;
void DFlash::Reset() {
  impl_->Reset();
}
void DFlash::Capture(std::size_t layer, const float* hidden, std::size_t rows,
                     std::size_t position, hipStream_t source_stream,
                     bool defer, const std::function<bool()>& cancelled) {
  impl_->Capture(layer, hidden, rows, position, source_stream, defer,
                 cancelled);
}
void DFlash::CommitCaptured(std::size_t rows,
                            const std::function<bool()>& cancelled) {
  impl_->CommitCaptured(rows, cancelled);
}
void DFlash::AppendTaps(const void* taps, std::size_t rows,
                        std::size_t position, hipStream_t source_stream,
                        const std::function<bool()>& cancelled) {
  if (impl_->pending || impl_->seen)
    throw std::logic_error("DFlash2 has uncommitted captured rows");
  Check(hipStreamSynchronize(source_stream), "finish external target taps");
  impl_->Inject(taps, rows, position, cancelled);
}
std::vector<std::uint32_t> DFlash::Propose(
    std::uint32_t anchor, const std::function<bool()>& cancelled) {
  return impl_->Propose(anchor, cancelled);
}
void DFlash::Truncate(std::size_t frontier) {
  if (!impl_->ready || frontier > impl_->frontier)
    throw std::invalid_argument("DFlash2 cannot extend context by truncation");
  impl_->Fence({});
  impl_->frontier = frontier;
  impl_->pending = false;
  impl_->seen = 0;
}
std::size_t DFlash::ContextTokens() const {
  return impl_->frontier;
}
}  // namespace gufo::models::vibevoice::hip
