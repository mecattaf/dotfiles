// SPDX-License-Identifier: MIT
#include "artifact.hpp"

#include <initializer_list>
#include <cmath>
#include <stdexcept>
#include <string>
#include <vector>
#include <variant>

namespace reax::d3 {
namespace {
void Tensor(const gufo::core::GgufReader& reader, const std::string& name,
              std::initializer_list<std::uint64_t> shape,
              gufo::core::GgmlType type) {
  const auto* tensor = reader.FindTensor(name);
  if (!tensor || tensor->dimensions != std::vector<std::uint64_t>(shape) ||
      tensor->type != type)
    throw std::runtime_error("invalid D3 reference tensor shape or precision: " + name);
}
}  // namespace
std::vector<std::uint64_t> IntegerMetadata(
    const gufo::core::GgufReader& reader,std::string_view key) {
  const auto* metadata=reader.FindMetadata(key);
  if(metadata) {
    if(const auto* values=std::get_if<std::vector<std::uint64_t>>(&metadata->value)) return *values;
    if(const auto* values=std::get_if<std::vector<std::int64_t>>(&metadata->value)) {
      std::vector<std::uint64_t> out;
      for(const auto value:*values) {
        if(value<0) throw std::runtime_error("negative integer in D3 metadata");
        out.push_back(static_cast<std::uint64_t>(value));
      }
      return out;
    }
  }
  throw std::runtime_error("missing integer-array D3 metadata: "+std::string(key));
}
void ValidateArtifact(const gufo::core::GgufReader& reader,
                        ArtifactPrecision precision) {
  if (precision != ArtifactPrecision::kReference16 &&
      precision != ArtifactPrecision::kQ8Candidate)
    throw std::invalid_argument("unknown D3 artifact precision policy");
  if (reader.GetMetadataString("general.architecture") != "qwen35" ||
      reader.GetMetadataString("reax.checkpoint") != "d3-ultra" ||
      reader.GetMetadataString("reax.attention") != "prefix_bidir" ||
      reader.GetMetadataString("reax.prompt_layout") != "header-v1" ||
      reader.GetMetadataString("reax.source_revision") != "3ac9ff15579ca9193a0d44f4fa9056f2ea62731d" ||
      reader.GetMetadataString("reax.release_revision") != "5fe7ccea482bc7d63c65296eae1df5763ce04564" ||
      reader.GetMetadataUint64("reax.layer_executions") != 64)
    throw std::runtime_error("not the pinned REAX-1.4 D3 reference artifact");
  using gufo::core::GgmlType;
  const auto* temperatures=reader.FindMetadata("reax.temperatures");
  const auto bounds=IntegerMetadata(reader,"reax.temperature_bounds");
  const auto* t=temperatures ? std::get_if<std::vector<double>>(&temperatures->value) : nullptr;
  if(bounds!=std::vector<std::uint64_t>{1,4,16} || !t || t->size()!=4 ||
     std::abs((*t)[0]-1.046)>1e-6 || (*t)[1]!=1 || (*t)[2]!=1 || (*t)[3]!=1)
    throw std::runtime_error("D3 request-count temperature table differs from the release");
  constexpr auto f32 = GgmlType::kF32, bf16 = GgmlType::kBF16;
  const auto projection = precision == ArtifactPrecision::kQ8Candidate
                              ? GgmlType::kQ8_0 : bf16;
  Tensor(reader,"token_embd.weight",{5120,248320},bf16);
  Tensor(reader,"output_norm.weight",{5120},f32);
  Tensor(reader,"reax.readout.weight",{5120,255},f32);
  for (std::size_t i=0;i<64;++i) {
    const auto at="blk."+std::to_string(i)+".";
    Tensor(reader,at+"attn_norm.weight",{5120},f32);
    Tensor(reader,at+"post_attention_norm.weight",{5120},f32);
    Tensor(reader,at+"ffn_gate.weight",{5120,17408},projection);
    Tensor(reader,at+"ffn_up.weight",{5120,17408},projection);
    Tensor(reader,at+"ffn_down.weight",{17408,5120},projection);
    if (i%4==3) {
      Tensor(reader,at+"attn_q.weight",{5120,12288},projection);
      Tensor(reader,at+"attn_k.weight",{5120,1024},projection);
      Tensor(reader,at+"attn_v.weight",{5120,1024},projection);
      Tensor(reader,at+"attn_output.weight",{6144,5120},projection);
      Tensor(reader,at+"attn_q_norm.weight",{256},f32);
      Tensor(reader,at+"attn_k_norm.weight",{256},f32);
    } else {
      Tensor(reader,at+"attn_qkv.weight",{5120,10240},projection);
      Tensor(reader,at+"attn_gate.weight",{5120,6144},projection);
      Tensor(reader,at+"ssm_alpha.weight",{5120,48},bf16);
      Tensor(reader,at+"ssm_beta.weight",{5120,48},bf16);
      Tensor(reader,at+"ssm_a",{48},f32);
      Tensor(reader,at+"ssm_dt.bias",{48},f32);
      Tensor(reader,at+"ssm_conv1d.weight",{4,10240},f32);
      Tensor(reader,at+"ssm_norm.weight",{128},f32);
      Tensor(reader,at+"ssm_out.weight",{6144,5120},bf16);
    }
  }
}
}  // namespace reax::d3
