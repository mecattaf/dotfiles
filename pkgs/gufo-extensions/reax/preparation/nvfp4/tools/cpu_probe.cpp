// SPDX-License-Identifier: MIT
#include "quantize.hpp"
#include <gufo/ext/json.hpp>

#include <cfenv>
#include <fstream>
#include <iostream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <vector>

using Value=gufo::json::Value;
namespace {
const Value& Field(const Value& value,const char* key) {
  const auto* found=value.find(key);
  if(!found) throw std::invalid_argument(std::string("missing fixture field:")+key);
  return *found;
}
template<class T> void Equal(const std::vector<T>& actual,const Value& expected,
                              const std::string& id,const char* field) {
  if(!expected.is_array() || expected.size()!=actual.size())
    throw std::runtime_error(id+": wrong result geometry for "+field);
  for(std::size_t i=0;i<actual.size();++i)
    if(static_cast<std::uint64_t>(actual[i])!=expected.items()[i].as_size())
      throw std::runtime_error(id+": "+field+" differs at "+std::to_string(i)+
                               " actual="+std::to_string(actual[i])+
                               " expected="+std::to_string(expected.items()[i].as_size()));
}
}  // namespace
int main(int argc,char** argv) {
  if(argc!=2) {std::cerr<<"usage: nvfp4_cpu_probe static-goldens.json\n";return 2;}
  try {
    std::fesetround(FE_TONEAREST);
    std::ifstream input(argv[1]);
    if(!input) throw std::runtime_error("cannot read fixture file");
    const auto fixture=gufo::json::parse(std::string(std::istreambuf_iterator<char>(input),{}));
    std::size_t cases=0,elements=0;
    for(const auto& item:Field(fixture,"cases").items()) {
      const auto id=item.member_str("id");
      const auto& shape=Field(item,"shape").items();
      if(shape.size()!=2)throw std::runtime_error("invalid fixture shape");
      const auto rows=shape[0].as_size(), columns=shape[1].as_size();
      if(rows==0 || columns==0 || columns%16)throw std::runtime_error("invalid fixture geometry");
      std::vector<std::uint16_t> bits;
      for(const auto& value:Field(item,"input_bf16_bits").items())
        bits.push_back(static_cast<std::uint16_t>(value.as_size()));
      if(bits.size()!=rows*columns)throw std::runtime_error("invalid fixture input length");
      const float input_scale=reax::nvfp4_preparation::FromBits(
          static_cast<std::uint32_t>(Field(item,"input_global_scale_f32_bits").as_size()));
      const float g=1.0F/input_scale;
      if(reax::nvfp4_preparation::Bits(g)!=Field(item,"global_scale_f32_bits").as_size())
        throw std::runtime_error(id+": reciprocal differs");
      std::vector<std::uint8_t> packed(rows*columns/2), logical(rows*columns/16),
          swizzled(((rows+127)/128)*((columns/16+3)/4)*512,0);
      std::vector<std::uint32_t> decoded(rows*columns);
      for(std::size_t block=0;block<bits.size()/16;++block) {
        const auto result=reax::nvfp4_preparation::QuantizeBlock(bits.data()+block*16,g);
        logical[block]=result.scale;
        const auto row=block/(columns/16), group=block%(columns/16);
        swizzled[reax::nvfp4_preparation::ScaleOffset(row,group,columns)]=result.scale;
        for(unsigned i=0;i<8;++i)packed[block*8+i]=result.packed[i];
        for(unsigned i=0;i<16;++i)
          decoded[block*16+i]=reax::nvfp4_preparation::Bits(result.dequantized[i]);
      }
      Equal(packed,Field(item,"packed_e2m1_u8"),id,"packed codes");
      Equal(logical,Field(item,"scale_logical_e4m3_u8"),id,"logical scales");
      Equal(swizzled,Field(item,"scale_swizzled_e4m3_u8"),id,"swizzled scales");
      Equal(decoded,Field(item,"dequant_f32_bits"),id,"decoded F32 bits");
      ++cases;elements+=bits.size();
    }
    std::cout<<"{\"cpu_cases\":"<<cases<<",\"bf16_elements\":"<<elements
             <<",\"packed_scale_and_f32_bits_exact\":true,\"gpu_used\":false}\n";
  } catch(const std::exception& error) {std::cerr<<error.what()<<'\n';return 1;}
}
