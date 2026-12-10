// SPDX-License-Identifier: Apache-2.0
#include "member.hpp"
#include "engine.hpp"
#include "protocol.hpp"
#include "weights.hpp"
#include <gufo/ext/gguf_reader.hpp>
#include <algorithm>
#include <stdexcept>

namespace reax::gemma {
namespace {
struct GemmaPlan final : MemberPlan { std::vector<Sequence> sequences; };
class GemmaMember final : public Member {
 public:
  GemmaMember(std::string name,std::string model,const Value& config,std::uint32_t maximum,
                ArtifactPrecision precision,bool resident)
      : name_(std::move(name)),model_(std::move(model)),maximum_(maximum),resident_(resident) {
    std::string error;
    reader_=gufo::core::GgufReader::OpenFile(model_,&error);
    if(!reader_)throw std::runtime_error(error);
    if(reader_->GetMetadataString("reax.part")!=name_ ||
       reader_->GetMetadataString("reax.release_revision")!="5fe7ccea482bc7d63c65296eae1df5763ce04564")
      throw std::runtime_error("Gemma member identity/revision does not match the pinned release");
    ValidateSidecar(*reader_, config);
    // Validate the complete text model while startup is still CPU-only.
    const auto weights = native_donor::ModelWeights::Bind(*reader_, &error);
    if (!weights) throw std::runtime_error(error);
    const auto& geometry = weights->config;
    if (geometry.num_layers != 60 || geometry.hidden_size != 5376 ||
        geometry.ffn_size != 21504 || geometry.num_heads != 32 ||
        geometry.head_dim_global != 512 || geometry.head_dim_sliding != 256 ||
        geometry.sliding_window != 1024 || geometry.final_logit_softcap != 30.0F ||
        geometry.HasExperts())
      throw std::runtime_error("Gemma member does not have the released dense 31B geometry");
    const auto* head = reader_->FindTensor("reax.readout.weight");
    if (!head || head->type != gufo::core::GgmlType::kF32 ||
        head->dimensions != std::vector<std::uint64_t>{5376, 255})
      throw std::runtime_error("missing trained Gemma FP32 readout");
    ValidateArtifactPrecision(*reader_, precision);
    tokenizer_=reax::gemma::native_donor::Tokenizer::CreateFromGguf(*reader_,&error);
    if(!tokenizer_)throw std::runtime_error(error);
    protocol_=std::make_unique<Protocol>(*tokenizer_,config);
  }
  std::string Name() const override { return name_; }
  std::unique_ptr<MemberPlan> Plan(const Value& request) override {
    auto plan=std::make_unique<GemmaPlan>();
    plan->sequences=protocol_->Encode(request,maximum_);
    // The official per-part count: every planned sequence's whole length.
    for(const auto& sequence:plan->sequences)plan->tokens+=sequence.layout.tokens.size();
    return plan;
  }
  Value Run(const MemberPlan& base) override {
    const auto* plan=dynamic_cast<const GemmaPlan*>(&base);
    if(!plan)throw std::invalid_argument("wrong native Gemma member plan");
    std::uint32_t capacity = 0;
    for (const auto& sequence : plan->sequences)
      for (const auto position : sequence.layout.positions)
        capacity = std::max(capacity, position + 1);
    // Keep the validated mapping: reopening the path could load a replacement
    // checkpoint while retaining the old tokenizer and sidecar validation.
    std::unique_ptr<Engine> scoped;
    Engine* engine=nullptr;
    if(resident_) {
      if(!engine_) {
        engine_=std::make_unique<Engine>(reader_);  // weights only, once
        ++engine_loads_;
      }
      // Capacity growth rebuilds only the pass workspace: a narrow tier of
      // min(maximum, 8192) rows, then the declared maximum once a request
      // needs more. The weights stay resident.
      const auto narrow=std::min(maximum_,std::uint32_t{8192});
      if(engine_->capacity()<capacity || engine_->capacity()==0) {
        engine_->Reserve(capacity<=narrow?narrow:std::max(capacity,maximum_));
        engine_capacity_=engine_->capacity();
        ++workspace_builds_;
      }
      engine=engine_.get();
    } else {
      scoped=std::make_unique<Engine>(reader_,capacity);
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
  std::string name_,model_;
  std::uint32_t maximum_;
  bool resident_;
  std::unique_ptr<Engine> engine_;
  std::uint32_t engine_capacity_=0;
  std::size_t engine_loads_=0;
  std::size_t workspace_builds_=0;
  std::shared_ptr<const gufo::core::GgufReader> reader_;
  std::unique_ptr<reax::gemma::native_donor::Tokenizer> tokenizer_;
  std::unique_ptr<Protocol> protocol_;
};
} // namespace
std::unique_ptr<Member> CreateMember(std::string name,std::string model,
    const Value& config,std::uint32_t maximum, ArtifactPrecision precision, bool resident) {
  if((name!="utopia" && name!="karpo") || maximum==0 || maximum>32768)
    throw std::invalid_argument("Gemma member must be utopia/karpo with capacity1..32768");
  return std::make_unique<GemmaMember>(std::move(name),std::move(model),config,maximum,precision,resident);
}
} // namespace reax::gemma
