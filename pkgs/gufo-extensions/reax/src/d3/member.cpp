// SPDX-License-Identifier: MIT
#include "member.hpp"

#include "artifact.hpp"
#include "engine.hpp"
#include "protocol.hpp"

#include <algorithm>
#include <mutex>
#include <set>
#include <stdexcept>
#include <utility>

namespace reax::d3 {
namespace {
struct Packed {
  std::vector<std::uint32_t> ids;
  std::vector<std::uint32_t> ends;
  std::vector<Question> questions;
};
struct Plan final : MemberPlan {
  std::vector<Packed> packs;
  float temperature;
};
class NativeMember final : public reax::Member {
public:
  NativeMember(std::shared_ptr<const gufo::core::GgufReader> reader,
                 std::unique_ptr<gufo::tokenization::QwenTokenizer> tokenizer,
                 std::vector<std::string> codes, std::size_t maximum,
                 ArtifactPrecision precision)
      : reader_(std::move(reader)), tokenizer_(std::move(tokenizer)),
        codes_(std::move(codes)), maximum_(maximum), precision_(precision) {}
  std::string Name() const override { return "d3u"; }
  std::unique_ptr<MemberPlan> Plan(const Value& request) override {
    const auto rows = Encode(request,*tokenizer_,codes_,maximum_);
    auto plan=std::make_unique<::reax::d3::Plan>();
    plan->temperature=D3Temperature(rows.size());
    const auto ordinary_cap=std::min<std::size_t>(maximum_,24576);
    for (const auto& row: rows) {
      if (row.ids.size()>100000)
        throw std::invalid_argument("D3 release per-item packed cap exceeded; input is never truncated");
      const auto suffix=row.ids.size()-row.state_end;
      bool append=false;
      if (!plan->packs.empty()) {
        auto& current=plan->packs.back();
        append=current.ends[0]==row.state_end &&
               std::equal(row.ids.begin(),row.ids.begin()+row.state_end,current.ids.begin()) &&
               current.ids.size()+suffix<=ordinary_cap;
      }
      if (!append) {
        Packed pack;
        pack.ids.assign(row.ids.begin(),row.ids.begin()+row.state_end);
        pack.ends.push_back(static_cast<std::uint32_t>(row.state_end));
        plan->packs.push_back(std::move(pack));
      }
      auto& pack=plan->packs.back();
      pack.ids.insert(pack.ids.end(),row.ids.begin()+row.state_end,row.ids.end());
      pack.ends.push_back(static_cast<std::uint32_t>(pack.ids.size()));
      pack.questions.push_back(row.question);
    }
    return plan;
  }
  Value Run(const MemberPlan& abstract) override {
    const auto& plan=dynamic_cast<const ::reax::d3::Plan&>(abstract);
    std::size_t capacity=0;
    for (const auto& pack:plan.packs) capacity=std::max(capacity,pack.ids.size());
    // This local owns every GPU weight and activation allocation. Scores()
    // synchronously copies readouts to host; destruction releases them before
    // the ensemble begins another member. A later request reloads this member.
    Engine engine(reader_,capacity,precision_);
    Value out=Value::object();
    for (const auto& pack:plan.packs) {
      const auto logits=engine.Scores(pack.ids,pack.ends);
      if (logits.size()!=pack.questions.size()) throw std::runtime_error("D3 readout row mismatch");
      for (std::size_t i=0;i<logits.size();++i) {
        const auto& question=pack.questions[i];
        const auto p=Calibrate(std::span(logits[i]).first(question.keys.size()),plan.temperature,0);
        Value distribution=Value::object();
        for (std::size_t j=0;j<p.size();++j) distribution[question.keys[j]]=p[j];
        out[question.id]=std::move(distribution);
      }
    }
    return out;
  }
private:
  std::shared_ptr<const gufo::core::GgufReader> reader_;
  std::unique_ptr<gufo::tokenization::QwenTokenizer> tokenizer_;
  std::vector<std::string> codes_;
  std::size_t maximum_;
  ArtifactPrecision precision_;
};
class ComponentRunner final : public gufo::ext::DecisionRunner {
public:
  explicit ComponentRunner(std::unique_ptr<reax::Member> member):member_(std::move(member)){}
  Value Decide(const Value& request) override {
    const std::lock_guard lock(mutex_);
    auto plan=member_->Plan(request);
    const std::vector<PartResult> result{{"d3u",1,member_->Run(*plan)}};
    Value out=Value::object();
    out["model"]=ModelId();
    out["answers"]=Mix(Questions(request),result);
    out["precision"]="unqualified reference: BF16 weights, FP16 projections, FP32 accumulation/readout";
    return out;
  }
  std::string ModelId() const override {return "reax14-d3u-native-reference";}
private:
  std::unique_ptr<reax::Member> member_;
  std::mutex mutex_;
};
}  // namespace

std::unique_ptr<reax::Member> CreateMember(std::string weights,
    std::size_t maximum_context_tokens, ArtifactPrecision precision) {
  if (maximum_context_tokens==0 || maximum_context_tokens>131072)
    throw std::invalid_argument("D3 reference context must be 1..131072");
  std::string error;
  auto reader=gufo::core::GgufReader::OpenFile(weights,&error);
  if (!reader) throw std::runtime_error(error);
  ValidateArtifact(*reader,precision);
  auto tokenizer=gufo::tokenization::QwenTokenizer::CreateFromGguf(*reader,&error);
  if (!tokenizer) throw std::runtime_error(error);
  std::vector<std::string> codes;
  std::set<std::uint32_t> ids;
  const auto trained_ids=IntegerMetadata(*reader,"reax.answer_token_ids");
  if(trained_ids.size()!=255)
    throw std::runtime_error("D3 artifact must carry its trained readout token ids");
  for (const auto code:reader->GetMetadataStringArray("reax.answer_codes")) {
    const auto encoded=tokenizer->Encode(code);
    if (encoded.size()!=1 || !ids.insert(encoded[0]).second ||
        codes.size()>=trained_ids.size() || encoded[0]!=trained_ids[codes.size()])
      throw std::runtime_error("D3 answer codes are not distinct single tokens");
    codes.emplace_back(code);
  }
  if (codes.size()!=255) throw std::runtime_error("D3 artifact must carry 255 trained answer codes");
  return std::make_unique<NativeMember>(std::move(reader),std::move(tokenizer),
      std::move(codes),maximum_context_tokens,precision);
}
std::unique_ptr<gufo::ext::DecisionRunner> CreateComponentRunner(
    const gufo::ext::DecisionRunnerOptions& options,std::string* error) {
  try {
    return std::make_unique<ComponentRunner>(CreateMember(options.model_root,options.maximum_context_tokens));
  } catch(const std::exception& failure) {
    if(error) *error=failure.what();
    return nullptr;
  }
}
}  // namespace reax::d3
