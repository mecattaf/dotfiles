// SPDX-License-Identifier: MIT
// Development CPU payload inspection; uses Gufo's real row dequantizer.
#include <gufo/ext/experimental/ggml_dequant.hpp>
#include <gufo/ext/gguf_reader.hpp>
#include <gufo/ext/json.hpp>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <iostream>
#include <set>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

using gufo::core::GgmlType;
using gufo::core::GgufTensorInfo;
using gufo::json::Value;
namespace {
struct Error {
  std::size_t count = 0;
  double squared = 0, reference_squared = 0, candidate_squared = 0;
  double dot = 0, maximum = 0;
  void Add(float reference, float candidate) {
    if (!std::isfinite(reference) || !std::isfinite(candidate))
      throw std::runtime_error("nonfinite decoded row value");
    const double a = reference, b = candidate, difference = b-a;
    ++count; squared += difference*difference;
    reference_squared += a*a; candidate_squared += b*b; dot += a*b;
    maximum = std::max(maximum, std::abs(difference));
  }
  Value Json() const {
    Value out = Value::object();
    out["elements"] = static_cast<unsigned long long>(count);
    out["maximum_absolute_error"] = maximum;
    out["rms_error"] = std::sqrt(squared/count);
    out["relative_rms_error"] = reference_squared > 0
        ? Value(std::sqrt(squared/reference_squared)) : Value();
    out["cosine"] = reference_squared > 0 && candidate_squared > 0
        ? Value(dot/std::sqrt(reference_squared*candidate_squared)) : Value();
    return out;
  }
};
bool Selected(std::string_view name) {
  for (const auto layer : {0,3,5,31,59,63})
    if (name.starts_with("blk."+std::to_string(layer)+".")) return true;
  return false;
}
std::vector<float> Decode(const GgufTensorInfo& tensor, std::size_t row) {
  if (tensor.dimensions.size()!=2 || row>=tensor.dimensions[1])
    throw std::runtime_error("invalid sampled row geometry");
  const auto columns = tensor.dimensions[0];
  const auto stride = gufo::core::EncodedSizeBytes(tensor.type,columns);
  if (stride==0 || row>=tensor.size_bytes/stride)
    throw std::runtime_error("invalid sampled row payload size");
  std::vector<float> result(columns);
  const auto* data = static_cast<const std::byte*>(tensor.data)+row*stride;
  if (!gufo::quant::DequantizeRow(tensor.type,data,result.data(),columns))
    throw std::runtime_error("native Gufo dequantizer rejected "+std::string(tensor.name));
  return result;
}
} // namespace
int main(int argc,char** argv) {
  if (argc!=3) {
    std::cerr<<"usage: quantization_error_probe source-BF16.gguf candidate-Q8.gguf\n";
    return 2;
  }
  try {
    std::string error;
    const auto source = gufo::core::GgufReader::OpenFile(argv[1],&error);
    if (!source) throw std::runtime_error(error);
    const auto candidate = gufo::core::GgufReader::OpenFile(argv[2],&error);
    if (!candidate) throw std::runtime_error(error);
    if (source->GetTensors().size()!=candidate->GetTensors().size())
      throw std::runtime_error("source/candidate tensor counts differ");
    Value rows = Value::array();
    Error aggregate;
    std::size_t protected_count = 0, protected_bytes = 0, sampled_tensors = 0;
    bool head = false;
    for (const auto& original : source->GetTensors()) {
      const auto* quantized = candidate->FindTensor(original.name);
      if (!quantized || quantized->dimensions!=original.dimensions)
        throw std::runtime_error("source/candidate shape differs: "+std::string(original.name));
      if (original.type==GgmlType::kF32) {
        if (quantized->type!=GgmlType::kF32 ||
            quantized->size_bytes!=original.size_bytes ||
            std::memcmp(original.data,quantized->data,original.size_bytes)!=0)
          throw std::runtime_error("protected F32 bytes differ: "+std::string(original.name));
        ++protected_count; protected_bytes += original.size_bytes;
        head = head || original.name=="reax.readout.weight";
      }
      if (quantized->type!=GgmlType::kQ8_0 || !Selected(original.name)) continue;
      if (original.type!=GgmlType::kBF16 || original.dimensions.size()!=2)
        throw std::runtime_error("expected BF16 source projection: "+std::string(original.name));
      ++sampled_tensors;
      const auto count = original.dimensions[1];
      const std::set<std::size_t> indices{0,count/2,count-1};
      for (const auto index : indices) {
        const auto a = Decode(original,index), b = Decode(*quantized,index);
        Error local;
        for (std::size_t column=0;column<a.size();++column) {
          local.Add(a[column],b[column]); aggregate.Add(a[column],b[column]);
        }
        auto result = local.Json();
        result["tensor"] = std::string(original.name);
        result["row"] = static_cast<unsigned long long>(index);
        rows.push_back(std::move(result));
      }
    }
    if (!head || aggregate.count==0)
      throw std::runtime_error("missing trained F32 head or sampled Q8 payload");
    Value out = Value::object();
    out["schema"] = "reax-native-quantization-payload-probe-v1";
    out["gufo_revision"] = "06aea4c2a05a199eb053e10a14ec6ee4b858673f";
    out["decoder"] = "gufo::quant::DequantizeRow from existing Gufo core archive";
    out["source"] = argv[1]; out["candidate"] = argv[2];
    out["gpu_used"] = false; out["backbone_inference"] = false;
    out["qualified"] = false;
    out["head_and_all_F32_bytes_exact"] = true;
    out["protected_F32_tensors"] = static_cast<unsigned long long>(protected_count);
    out["protected_F32_bytes"] = static_cast<unsigned long long>(protected_bytes);
    out["sampled_tensors"] = static_cast<unsigned long long>(sampled_tensors);
    out["sampled_rows"] = static_cast<unsigned long long>(rows.size());
    out["aggregate"] = aggregate.Json(); out["rows"] = std::move(rows);
    out["scope"] = "Native CPU decoding of sampled real Q8 rows vs stored BF16 source; no projection, activation, attention, recurrence or model quality claim.";
    std::cout<<out.dump()<<'\n';
  } catch (const std::exception& failure) {
    std::cerr<<failure.what()<<'\n';return 1;
  }
}
