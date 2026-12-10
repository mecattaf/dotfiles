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
std::vector<float> Flat(const std::vector<std::vector<float>>& rows) {
  std::vector<float> out;
  for (const auto& row : rows) out.insert(out.end(), row.begin(), row.end());
  return out;
}
class NativeMember final : public reax::Member {
public:
  NativeMember(std::shared_ptr<const gufo::core::GgufReader> reader,
                 std::unique_ptr<gufo::tokenization::QwenTokenizer> tokenizer,
                 std::vector<std::string> codes, std::size_t maximum,
                 ArtifactPrecision precision, bool resident)
      : reader_(std::move(reader)), tokenizer_(std::move(tokenizer)),
        codes_(std::move(codes)), maximum_(maximum), precision_(precision),
        resident_(resident) {
    // E3 test wiring (E5 resolves this file): a resident member uploads its
    // weights once, here, and only ever re-reserves the pass workspace.
    if (resident_) {
      engine_=std::make_unique<Engine>(reader_,precision_);
      ++engine_loads_;
    }
  }
  std::string Name() const override { return "d3u"; }
  std::unique_ptr<MemberPlan> Plan(const Value& request) override {
    const auto rows = Encode(request,*tokenizer_,codes_,maximum_);
    auto plan=std::make_unique<::reax::d3::Plan>();
    plan->temperature=D3Temperature(rows.size());
    const auto ordinary_cap=std::min<std::size_t>(maximum_,24576);
    for (const auto& row: rows) {
      // The official per-part count: every question's full state+question row.
      plan->tokens+=row.ids.size();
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
    // A scoped engine owns every GPU weight and activation allocation.
    // Scores() synchronously copies readouts to host; destruction releases
    // them before the ensemble begins another member, and a later request
    // reloads this member. A resident member keeps one engine instead.
    std::unique_ptr<Engine> scoped;
    Engine* engine=nullptr;
    if (resident_) {
      if (engine_->Capacity()<capacity) {
        // Grow-only tiers: 8,192 rows, the ordinary pack cap (24,576), then
        // the pack itself. Weights stay; only the workspace is re-reserved.
        const std::size_t wanted=capacity<=8192 ? 8192
            : capacity<=24576 ? 24576 : capacity;
        engine_->Reserve(wanted);
        ++workspace_reserves_;
      }
      engine=engine_.get();
    } else {
      scoped=std::make_unique<Engine>(reader_,capacity,precision_);
      engine=scoped.get();
    }
    const bool traced=!plan.trace.empty();
    Value units=Value::array();
    Value out=Value::object();
    for (std::size_t index=0;index<plan.packs.size();++index) {
      const auto& pack=plan.packs[index];
      std::vector<std::vector<float>> logits;
      if (traced) {
        // Same forward as Scores(); the trace only adds host copies.
        std::vector<LayerTrace> layers;
        std::vector<std::vector<float>> hidden;
        logits=engine->TraceScores(pack.ids,pack.ends,layers,&hidden);
        units.push_back(TraceUnit(plan,index,layers,hidden,logits));
      } else {
        logits=engine->Scores(pack.ids,pack.ends);
      }
      if (logits.size()!=pack.questions.size()) throw std::runtime_error("D3 readout row mismatch");
      for (std::size_t i=0;i<logits.size();++i) {
        const auto& question=pack.questions[i];
        const auto p=Calibrate(std::span(logits[i]).first(question.keys.size()),plan.temperature,0);
        Value distribution=Value::object();
        for (std::size_t j=0;j<p.size();++j) distribution[question.keys[j]]=p[j];
        out[question.id]=std::move(distribution);
      }
    }
    if (traced) {
      Value index=Value::object();
      index["schema"]="reax14-native-trace-part-v1";
      index["part"]="d3u";
      index["tokens"]=plan.tokens;
      index["temperature"]=plan.temperature;
      index["layers"]=64;
      index["hidden"]=5120;
      index["boundary"]="layers[l][q]: residual x+y after layer l's MLP at question q's last token in the packed state-once forward; final_hidden: final RMSNorm output, BF16-rounded as the readout reads it; logits: FP32 trained readout of all 255 codes before temperature";
      index["units"]=std::move(units);
      WriteTraceIndex(plan.trace,index);
    }
    return out;
  }
  Value Residency() const override {
    if (!resident_) return {};
    Value out=Value::object();
    out["capacity_tokens"]=engine_->Capacity();
    out["engine_loads"]=engine_loads_;
    out["workspace_reserves"]=workspace_reserves_;
    out["pass_bytes"]=Engine::PassBytes(engine_->Capacity());
    out["resident_bytes"]=engine_->ResidentBytes();
    return out;
  }
private:
  static Value TraceUnit(const ::reax::d3::Plan& plan,std::size_t index,
                         const std::vector<LayerTrace>& layers,
                         const std::vector<std::vector<float>>& hidden,
                         const std::vector<std::vector<float>>& logits) {
    const auto& pack=plan.packs[index];
    const auto questions=pack.questions.size();
    if (layers.size()!=64 || hidden.size()!=questions || logits.size()!=questions)
      throw std::runtime_error("D3 trace shape mismatch");
    std::vector<float> residuals;
    for (const auto& layer:layers) {
      if (layer.question_residuals.size()!=questions*5120)
        throw std::runtime_error("D3 trace residual shape mismatch");
      residuals.insert(residuals.end(),layer.question_residuals.begin(),layer.question_residuals.end());
    }
    const auto stem="pack"+std::to_string(index);
    Value unit=Value::object();
    unit["pack"]=index;
    Value ids=Value::array(), rows=Value::array();
    for (std::size_t i=0;i<questions;++i) {
      ids.push_back(pack.questions[i].id);
      rows.push_back(static_cast<std::size_t>(pack.ends[i+1]-1));
    }
    unit["questions"]=std::move(ids);
    unit["rows"]=std::move(rows);
    unit["forward_tokens"]=pack.ids.size();
    unit["state_end"]=static_cast<std::size_t>(pack.ends[0]);
    unit["layers"]=WriteTraceArray(plan.trace,stem+"-layers.f32",residuals,{64,questions,5120});
    unit["final_hidden"]=WriteTraceArray(plan.trace,stem+"-final_hidden.f32",Flat(hidden),{questions,5120});
    unit["logits"]=WriteTraceArray(plan.trace,stem+"-logits.f32",Flat(logits),{questions,255});
    return unit;
  }
  std::shared_ptr<const gufo::core::GgufReader> reader_;
  std::unique_ptr<gufo::tokenization::QwenTokenizer> tokenizer_;
  std::vector<std::string> codes_;
  std::size_t maximum_;
  ArtifactPrecision precision_;
  bool resident_;
  std::unique_ptr<Engine> engine_;
  std::size_t engine_loads_=0;
  std::size_t workspace_reserves_=0;
};
}  // namespace

std::unique_ptr<reax::Member> CreateMember(std::string weights,
    std::size_t maximum_context_tokens, ArtifactPrecision precision, bool resident) {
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
      std::move(codes),maximum_context_tokens,precision,resident);
}
}  // namespace reax::d3
