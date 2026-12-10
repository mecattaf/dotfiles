// SPDX-License-Identifier: Apache-2.0
#include "member.hpp"
#include "engine.hpp"
#include "protocol.hpp"
#include "release_defaults.hpp"
#include "weights.hpp"
#include <algorithm>
#include <stdexcept>

namespace reax::gemma {
namespace {
struct GemmaPlan final : MemberPlan {
  std::vector<Sequence> sequences;
  // Rows the largest virtual branch of the plan needs.
  std::uint32_t capacity = 0;
};
class GemmaMember final : public Member {
 public:
  GemmaMember(std::string name,std::shared_ptr<const WeightSource> source,const Value& config,
                std::uint32_t maximum,ArtifactPrecision precision,bool resident)
      : name_(std::move(name)),source_(std::move(source)),maximum_(maximum),resident_(resident) {
    if(!source_)throw std::invalid_argument("Gemma member needs a weight source");
    // The source validated the member identity, the complete text model, the
    // released geometry and the trained FP32 head while startup is CPU-only.
    ValidateReleasedGeometry(source_->Weights().config);
    source_->ValidateDecisionConfig(config);
    source_->ValidatePrecision(precision);
    tokenizer_=source_->CreateTokenizer();
    if(!tokenizer_)throw std::runtime_error("Gemma member has no tokenizer");
    protocol_=std::make_unique<Protocol>(*tokenizer_,config);
  }
  std::string Name() const override { return name_; }
  std::unique_ptr<MemberPlan> Plan(const Value& request) override {
    auto plan=std::make_unique<GemmaPlan>();
    plan->sequences=protocol_->Encode(request,maximum_);
    // The official per-part count: every planned sequence's whole length.
    for(const auto& sequence:plan->sequences) {
      plan->tokens+=sequence.layout.tokens.size();
      for(const auto position:sequence.layout.positions)
        plan->capacity=std::max(plan->capacity,position+1);
    }
    // A pass PassBytes cannot size is refused here, as partial coverage.
    if(plan->capacity==0 || plan->capacity>32768)
      throw std::invalid_argument("Gemma request needs 1..32768 rows; input is never truncated");
    // Shared-prefix reuse (kGemmaPrefixReuse) runs a multi-question sequence
    // as one pass of its whole layout where that fits 32768 rows; the pass
    // and its admission are then that many rows (Engine::PassRows).
    for(const auto& sequence:plan->sequences)
      plan->capacity=std::max(plan->capacity,Engine::PassRows(sequence.layout,kGemmaPrefixReuse));
    return plan;
  }
  std::uint64_t ResidentBytes() const override {
    if(!resident_)return 0;
    return engine_?engine_->ResidentBytes():Engine::WeightBytes(*source_);
  }
  void Load() override {
    if(!resident_ || engine_)return;
    engine_=std::make_unique<Engine>(source_);  // weights only, once
    ++engine_loads_;
  }
  std::uint64_t PassBytes(const MemberPlan& base) const override {
    const auto* plan=dynamic_cast<const GemmaPlan*>(&base);
    if(!plan)throw std::invalid_argument("wrong native Gemma member plan");
    // Engine::PassBytes is already whole 2 MiB takes (PassArena::TakeBytes).
    return resident_ && pass_?Engine::PassBytes(plan->capacity):0;
  }
  void SetPassAllocator(PassAllocator* allocator) override { pass_=allocator; }
  Value Run(const MemberPlan& base) override {
    const auto* plan=dynamic_cast<const GemmaPlan*>(&base);
    if(!plan)throw std::invalid_argument("wrong native Gemma member plan");
    const std::uint32_t capacity=plan->capacity;
    // Keep the validated source: reopening the path could load a replacement
    // checkpoint while retaining the old tokenizer and sidecar validation.
    std::unique_ptr<Engine> scoped;
    Engine* engine=nullptr;
    // Drops a pass workspace built in the runner's arena before the runner
    // rewinds it; the weights stay.
    struct ArenaWorkspace {
      Engine* engine=nullptr;
      ~ArenaWorkspace() { if(engine)engine->Release(); }
    } arena;
    if(resident_) {
      Load();
      if(pass_) {
        // Under a runner: this pass's workspace comes from the shared arena,
        // exactly PassBytes(plan), and is taken again on every Run.
        engine_->Reserve(capacity,*pass_);
        arena.engine=engine_.get();
        engine_capacity_=capacity;
        ++workspace_builds_;
      } else {
        // Component runner: the engine owns a workspace that only grows, a
        // narrow tier of min(maximum, 8192) rows, then the declared maximum
        // once a request needs more. The weights stay resident.
        const auto narrow=std::min(maximum_,std::uint32_t{8192});
        if(engine_->capacity()<capacity || engine_->capacity()==0) {
          engine_->Reserve(capacity<=narrow?narrow:std::max(capacity,maximum_));
          engine_capacity_=engine_->capacity();
          ++workspace_builds_;
        }
      }
      engine=engine_.get();
    } else {
      scoped=std::make_unique<Engine>(source_,capacity);
      engine=scoped.get();
    }
    const bool traced=!plan->trace.empty();
    Value units=Value::array();
    Value out=Value::object();
    for(std::size_t index=0;index<plan->sequences.size();++index) {
      const auto& sequence=plan->sequences[index];
      std::vector<BranchTrace> branches;
      const auto probabilities=engine->Forward(sequence.layout,sequence.counts,traced?&branches:nullptr);
      if(traced)TraceUnits(*plan,index,branches,units);
      for(std::size_t row=0;row<sequence.questions.size();++row) {
        const auto& q=sequence.questions[row];
        Value dist=Value::object();
        std::vector<double> values(probabilities[row].begin(),probabilities[row].end());
        const auto normalized=Distribution(values,q.keys.size());
        for(std::size_t option=0;option<q.keys.size();++option)dist[q.keys[option]]=normalized[option];
        out[q.id]=std::move(dist);
      }
    }
    if(traced) {
      Value index=Value::object();
      index["schema"]="reax14-native-trace-part-v1";
      index["part"]=name_;
      index["tokens"]=plan->tokens;
      index["layers"]=60;
      index["hidden"]=5376;
      index["boundary"]="layers[l]: decoder layer l output (after post-feed-forward norm, residual add and layer scale) at the virtual branch's marker row; final_hidden: final norm output at that row, FP32 before the readout's BF16 rounding; logits: BF16(final_hidden) @ F32 trained head for all 255 codes before softcap 30 and temperature";
      index["units"]=std::move(units);
      WriteTraceIndex(plan->trace,index);
    }
    return out;
  }
  Value Residency() const override {
    if(!resident_)return {};
    Value out=Value::object();
    out["capacity_tokens"]=static_cast<std::size_t>(engine_capacity_);
    out["engine_loads"]=engine_loads_;
    out["workspace_builds"]=workspace_builds_;
    out["pass_bytes"]=engine_capacity_==0?std::size_t{0}:static_cast<std::size_t>(Engine::PassBytes(engine_capacity_));
    out["resident_bytes"]=static_cast<std::size_t>(ResidentBytes());
    out["pass_memory"]=pass_?"runner arena":"engine";
    out["source"]=source_->Describe();
    return out;
  }
 private:
  static void TraceUnits(const GemmaPlan& plan,std::size_t index,
                         const std::vector<BranchTrace>& branches,Value& units) {
    const auto& sequence=plan.sequences[index];
    if(branches.size()!=sequence.questions.size() ||
       sequence.layout.markers.size()!=branches.size())
      throw std::runtime_error("Gemma trace branch count mismatch");
    for(std::size_t branch=0;branch<branches.size();++branch) {
      const auto& trace=branches[branch];
      const auto stem="seq"+std::to_string(index)+"-branch"+std::to_string(branch);
      Value unit=Value::object();
      unit["sequence"]=index;
      unit["branch"]=branch;
      unit["question"]=sequence.questions[branch].id;
      unit["layout_tokens"]=sequence.layout.tokens.size();
      unit["layout_marker_row"]=static_cast<std::size_t>(sequence.layout.markers[branch]);
      unit["virtual_tokens"]=static_cast<std::size_t>(trace.virtual_tokens);
      unit["virtual_shared_rows"]=static_cast<std::size_t>(trace.shared_rows);
      unit["virtual_marker_row"]=static_cast<std::size_t>(trace.marker);
      unit["layers"]=WriteTraceArray(plan.trace,stem+"-layers.f32",trace.layers,{60,5376});
      unit["final_hidden"]=WriteTraceArray(plan.trace,stem+"-final_hidden.f32",trace.final_hidden,{5376});
      unit["logits"]=WriteTraceArray(plan.trace,stem+"-logits.f32",trace.logits,{255});
      units.push_back(std::move(unit));
    }
  }
  std::string name_;
  std::shared_ptr<const WeightSource> source_;
  std::uint32_t maximum_;
  bool resident_;
  PassAllocator* pass_=nullptr;
  std::unique_ptr<Engine> engine_;
  std::uint32_t engine_capacity_=0;
  std::size_t engine_loads_=0;
  std::size_t workspace_builds_=0;
  std::unique_ptr<reax::gemma::native_donor::Tokenizer> tokenizer_;
  std::unique_ptr<Protocol> protocol_;
};
} // namespace
std::unique_ptr<Member> CreateMember(std::string name,std::shared_ptr<const WeightSource> source,
    const Value& config,std::uint32_t maximum, ArtifactPrecision precision, bool resident) {
  if((name!="utopia" && name!="karpo") || maximum==0 || maximum>32768)
    throw std::invalid_argument("Gemma member must be utopia/karpo with capacity1..32768");
  return std::make_unique<GemmaMember>(std::move(name),std::move(source),config,maximum,precision,resident);
}
} // namespace reax::gemma
