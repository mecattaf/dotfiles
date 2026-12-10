#ifndef GUFO_MODELS_GEMMA4_CONTINUATION_ADAPTER_HPP_
#define GUFO_MODELS_GEMMA4_CONTINUATION_ADAPTER_HPP_

#include <hip/hip_runtime.h>

#include <cstddef>
#include <functional>
#include <gufo/ext/adapter.hpp>
#include <memory>
#include <mutex>
#include <span>
#include <vector>

#include "continuation_hooks.hpp"
#include "engine.hpp"
#include "hip/kernels.hpp"

namespace reax::gemma::native_donor {

// One continuation's state, by component (ID = index + 1).
enum class ContinuationPart : std::uint8_t {
  kTokens,
  kKey,
  kValue,
  kLogits,
  kHidden,
  kMetadata,
};
struct ContinuationComponent {
  ::gufo::cache::ComponentDescriptor descriptor;
  ContinuationPart part;
  std::uint32_t layer{0};
};
// Image records a checkpoint holds. A session with more images is not
// captured: a restore that dropped records would prefill again from the first
// image it lacks.
inline constexpr std::size_t kContinuationImages = 1024;
using ContinuationBackingClass = ::gufo::cache::BackingClass;

// Serves Gemma 4 sessions to the component cache. Tokens and global-layer
// keys and values are append rows; sliding-layer keys and values are window
// rows held in the session's ring; the frontier logits, its hidden state (the
// MTP drafter's input) and metadata are private. The drafter reads the
// target's cache, so speculative decoding adds no components. The caller
// supplies the artifact and template identity; the adapter adds its layout.
//
// Captures copy their rows instead of lending the slot's: lent rows are
// copied anyway before the slot is reassigned or restored in place, one
// chunk per wait (a 22K-token prompt's global rows took 8-12 ms there),
// while a capture gathers them in one launch at about 100 GB/s. Copies wait
// only for their own session's queued writes (ContinuationFences), not for
// another session's prefill on the shared stream.
class ContinuationAdapter final : public ::gufo::cache::Adapter,
                                  public ContinuationFences {
public:
  ContinuationAdapter(std::shared_ptr<Model>, std::uint32_t context,
                      ::gufo::cache::Identity);
  ~ContinuationAdapter() override;
  [[nodiscard]] Session& GetSession(::gufo::cache::Slot&);
  // Orders `stream` after the work queued so far on the model's executor, so
  // reads of rows and frontier state see completed writes.
  void AfterExecution(hipStream_t stream) const;
  void BeforeMutation(std::span<ContinuationHooks* const> writers) override;
  [[nodiscard]] std::vector<::gufo::cache::BackingClass> BackingPlan(
      std::size_t ram_bytes) const override;
  [[nodiscard]] std::span<const ContinuationComponent> Layout() const {
    return components_;
  }
  [[nodiscard]] ::gufo::cache::Capabilities GetCapabilities() const override;
  [[nodiscard]] std::span<const ::gufo::cache::ComponentDescriptor> Components()
      const override;
  [[nodiscard]] ::gufo::cache::Identity CompatibilityIdentity() const override;
  [[nodiscard]] std::unique_ptr<::gufo::cache::Slot> CreateSlot(
      ::gufo::cache::MutationGuard&) override;
  [[nodiscard]] std::vector<::gufo::cache::ComponentPosition> Positions(
      const ::gufo::cache::Slot&) const override;
  [[nodiscard]] std::vector<::gufo::cache::Rows> PlanPrefill(
      const ::gufo::cache::Slot&, ::gufo::cache::Rows first, ::gufo::cache::Rows end) const override;
  /// Every component of an in-pass checkpoint stands at the boundary, as
  /// after a Sync to it.
  [[nodiscard]] std::vector<::gufo::cache::ComponentPosition>
  PrefillCheckpointPositions(const ::gufo::cache::Slot&,
                             ::gufo::cache::Rows boundary) const override;
  void BeginRestore(::gufo::cache::Slot&,
                    std::span<const ::gufo::cache::ComponentPosition>) override;
  [[nodiscard]] ::gufo::cache::Completion CapturePrivate(const ::gufo::cache::Slot&,
                                                 ::gufo::cache::ComponentId,
                                                 std::span<std::byte>,
                                                 ::gufo::cache::Stream&) override;
  [[nodiscard]] ::gufo::cache::Completion CapturePrivatePiece(const ::gufo::cache::Slot&,
                                                      ::gufo::cache::ComponentId,
                                                      std::size_t,
                                                      std::span<std::byte>,
                                                      ::gufo::cache::Stream&) override;
  [[nodiscard]] ::gufo::cache::Completion LoadPrivate(::gufo::cache::Slot&, ::gufo::cache::ComponentId,
                                              std::span<const std::byte>,
                                              ::gufo::cache::Stream&) override;
  [[nodiscard]] ::gufo::cache::Completion LoadPrivatePiece(::gufo::cache::Slot&,
                                                   ::gufo::cache::ComponentId,
                                                   std::size_t,
                                                   std::span<const std::byte>,
                                                   ::gufo::cache::Stream&) override;
  [[nodiscard]] ::gufo::cache::Completion CopyRowsOut(
      const ::gufo::cache::Slot&, ::gufo::cache::ComponentId, ::gufo::cache::Rows first,
      ::gufo::cache::Rows end, std::span<std::byte>, ::gufo::cache::Stream&) override;
  [[nodiscard]] ::gufo::cache::Completion CopyRowsIn(::gufo::cache::Slot&, ::gufo::cache::ComponentId,
                                             ::gufo::cache::Rows first, ::gufo::cache::Rows end,
                                             std::span<const std::byte>,
                                             ::gufo::cache::Stream&) override;
  [[nodiscard]] bool Validate(
      ::gufo::cache::Slot&, std::span<const ::gufo::cache::ComponentPosition>) override;
  [[nodiscard]] bool Invalidate(::gufo::cache::Slot&) noexcept override;

private:
  class State;
  struct Piece {
    std::byte* pointer;
    std::size_t bytes;
  };
  // AfterExecution for one slot: after its own writes only, once another
  // session's write has fenced them.
  void AfterExecution(State&, hipStream_t stream) const;
  // Whether the writes AfterExecution(State&) orders after have finished: a
  // gather launched now cannot hold the copy stream behind queued forwards.
  [[nodiscard]] bool Executed(const State&) const;
  [[nodiscard]] State& As(::gufo::cache::Slot&) const;
  [[nodiscard]] const State& As(const ::gufo::cache::Slot&) const;
  [[nodiscard]] const ContinuationComponent& Component(
      ::gufo::cache::ComponentId) const;
  // Device memory of rows [first, end) of a key or value component: one
  // piece, or two where a window range wraps the session's ring.
  [[nodiscard]] std::vector<Piece> RowPieces(State&,
                                             const ContinuationComponent&,
                                             ::gufo::cache::Rows first,
                                             ::gufo::cache::Rows end) const;
  // The private component's whole representation: device memory, or host
  // memory (`host`) the adapter copies on the calling thread.
  [[nodiscard]] Piece PrivateRegion(State&, const ContinuationComponent&,
                                    bool loading, bool* host) const;
  // `plan` runs host copies and lists device copies, which Transfer batches
  // into gathers on copy_stream_: one launches whenever the previous one has
  // finished, the rest at the first wait. The cache's streams carry no work: a
  // pooled stream can share a hardware queue with the model's stream, and
  // its completion then waited behind another session's prefill chunk.
  [[nodiscard]] ::gufo::cache::Completion Transfer(
      State&, bool load,
      const std::function<void(std::vector<rocm::CopyRun>&)>& plan);
  std::shared_ptr<Model> model_;
  std::uint32_t context_;
  std::uint32_t ring_;
  std::vector<ContinuationComponent> components_;
  std::vector<::gufo::cache::ComponentDescriptor> descriptors_;
  ::gufo::cache::Identity identity_;
  // Guards executed_ and every slot's fence state.
  mutable std::mutex executed_mutex_;
  hipEvent_t executed_{};
  std::vector<State*> states_;
  // High priority, so on a hardware queue of its own.
  hipStream_t copy_stream_{};
};
}  // namespace reax::gemma::native_donor
#endif
