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
  GemmaMember(std::string name,std::string model,const Value& config,std::uint32_t maximum)
      : name_(std::move(name)),model_(std::move(model)),maximum_(maximum) {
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
    for (const auto& tensor : reader_->GetTensors())
      if (tensor.type != gufo::core::GgmlType::kF32 &&
          tensor.type != gufo::core::GgmlType::kBF16)
        throw std::runtime_error("Gemma reference artifact contains an unqualified weight precision");
    tokenizer_=reax::gemma::native_donor::Tokenizer::CreateFromGguf(*reader_,&error);
    if(!tokenizer_)throw std::runtime_error(error);
    protocol_=std::make_unique<Protocol>(*tokenizer_,config);
  }
  std::string Name() const override { return name_; }
  std::unique_ptr<MemberPlan> Plan(const Value& request) override {
    auto plan=std::make_unique<GemmaPlan>();
    plan->sequences=protocol_->Encode(request,maximum_);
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
    Engine engine(reader_,capacity);
    Value out=Value::object();
    for(const auto& sequence:plan->sequences) {
      const auto probabilities=engine.Forward(sequence.layout,sequence.counts);
      for(std::size_t row=0;row<sequence.questions.size();++row) {
        const auto& q=sequence.questions[row];
        Value dist=Value::object();
        std::vector<double> values(probabilities[row].begin(),probabilities[row].end());
        const auto normalized=Distribution(values,q.keys.size());
        for(std::size_t option=0;option<q.keys.size();++option)dist[q.keys[option]]=normalized[option];
        out[q.id]=std::move(dist);
      }
    }
    return out;
  }
 private:
  std::string name_,model_;
  std::uint32_t maximum_;
  std::shared_ptr<const gufo::core::GgufReader> reader_;
  std::unique_ptr<reax::gemma::native_donor::Tokenizer> tokenizer_;
  std::unique_ptr<Protocol> protocol_;
};
} // namespace
std::unique_ptr<Member> CreateMember(std::string name,std::string model,
                                     const Value& config,std::uint32_t maximum) {
  if((name!="utopia" && name!="karpo") || maximum==0 || maximum>32768)
    throw std::invalid_argument("Gemma member must be utopia/karpo with capacity1..32768");
  return std::make_unique<GemmaMember>(std::move(name),std::move(model),config,maximum);
}
} // namespace reax::gemma
