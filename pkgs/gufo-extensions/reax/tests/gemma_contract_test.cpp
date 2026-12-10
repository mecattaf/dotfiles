// SPDX-License-Identifier: Apache-2.0
#include "decision_contract.hpp"
#include <algorithm>
#include <cmath>
#include <functional>
#include <iostream>
#include <stdexcept>
#include <string>
using reax::gemma::Layout;
using reax::gemma::VirtualBranch;
namespace {
void Require(bool yes, const char* message) {
  if (!yes) throw std::runtime_error(message);
}
Layout Multi() {
  return {{11,12,13,14,15,16,17,18}, {0,1,2,3,4,3,4,5},
          {0,0,0,1,1,2,2,2}, {4,7}};
}
Layout Single() { return {{11,12,13,14}, {0,1,2,3}, {0,0,0,0}, {3}}; }
// Original segmented mask from official engine/karpo_contract.py allowed(),
// independently of donor key ranges. Window3 bounds this synthetic case.
bool Official(const Layout& s, std::size_t q, std::size_t k, bool global) {
  const bool visible = s.segments[q] == 0 ? s.segments[k] == 0
                   : s.segments[k] == 0 || s.segments[k] == s.segments[q];
  const int delta = int(s.positions[q]) - int(s.positions[k]);
  return visible && (global || (delta >= 0 && delta < 3));
}
bool Donor(const VirtualBranch& v, std::size_t q, std::size_t k, bool global) {
  const auto hi = global ? std::max<unsigned>(q+1, v.global_key_ends[q]) : q+1;
  const auto lo = global || q+1 <= 3 ? 0 : q+1-3;
  return k >= lo && k < hi;
}
std::vector<double> Layer(const std::vector<double>& x,
                          const std::function<bool(std::size_t,std::size_t)>& mask) {
  // Two-channel deterministic dense attention; scale1 like Gemma donor.
  const auto n = x.size()/2;
  std::vector<double> out(x.size());
  for (std::size_t q=0; q<n; ++q) {
    std::vector<double> scores(n, -INFINITY);
    double maximum=-INFINITY;
    for (std::size_t k=0; k<n; ++k) if (mask(q,k)) {
      scores[k] = (x[2*q]*0.7-x[2*q+1]*0.2)*(x[2*k]*0.4+x[2*k+1]*0.3)
                 + (x[2*q]*0.1+x[2*q+1]*0.9)*(x[2*k]*0.6-x[2*k+1]*0.2);
      maximum=std::max(maximum,scores[k]);
    }
    double sum=0;
    for (auto& s:scores) { s=std::exp(s-maximum); sum+=s; }
    for (std::size_t k=0;k<n;++k) for (std::size_t d=0;d<2;++d)
      out[2*q+d]+=scores[k]/sum*x[2*k+d];
    for (std::size_t d=0;d<2;++d) out[2*q+d]=std::tanh(x[2*q+d]+out[2*q+d]);
  }
  return out;
}
void Numerical(const Layout& source) {
  const auto virtuals = reax::gemma::Expand(source);
  std::vector<double> original;
  for (auto token:source.tokens) { original.push_back(token*0.013); original.push_back(std::sin(token)); }
  std::vector<std::vector<double>> expanded;
  for (const auto& v:virtuals) {
    std::vector<double> x;
    for (auto row:v.source_rows) { x.push_back(original[2*row]); x.push_back(original[2*row+1]); }
    expanded.push_back(std::move(x));
  }
  for (bool global:{false,true,false,true}) {
    auto next = Layer(original,[&](auto q,auto k){return Official(source,q,k,global);});
    for (std::size_t i=0;i<virtuals.size();++i) {
      const auto& v=virtuals[i];
      expanded[i]=Layer(expanded[i],[&](auto q,auto k){return Donor(v,q,k,global);});
      for (std::size_t row=0;row<v.tokens.size();++row) for (std::size_t d=0;d<2;++d)
        Require(std::abs(expanded[i][2*row+d]-next[2*v.source_rows[row]+d])<1e-12,
                "virtual branch attention differs from original block attention");
    }
    original=std::move(next);
  }
}
} // namespace
int main(int argc,char** argv) {
  if (argc>1 && std::string(argv[1])=="--mask-probe") {
    std::cout << '['; bool first=true;
    for (const auto& layout:{Single(),Multi()}) {
      for (const auto& v:reax::gemma::Expand(layout)) for (bool global:{false,true}) {
        if (!first) std::cout<<',';
        first=false;
        std::cout<<"{\"global\":"<<(global?"true":"false")<<",\"source_rows\":[";
        for(std::size_t i=0;i<v.source_rows.size();++i){if(i)std::cout<<',';std::cout<<v.source_rows[i];}
        std::cout<<"],\"allowed\":[";
        for(std::size_t q=0;q<v.tokens.size();++q){if(q)std::cout<<',';std::cout<<'[';
          for(std::size_t k=0;k<v.tokens.size();++k){if(k)std::cout<<',';std::cout<<(Donor(v,q,k,global)?"true":"false");}
          std::cout<<']';}
        std::cout<<"]}";
      }
    }
    std::cout<<"]\n";return 0;
  }
  Numerical(Single()); Numerical(Multi());
  for (int bad=0;bad<4;++bad) {
    auto s=Multi();
    if(bad==0)s.positions[5]=5;
    if(bad==1)s.markers[0]=3;
    if(bad==2)s.segments[5]=3;
    if(bad==3)s.tokens.pop_back();
    bool rejected=false;
    try { (void)reax::gemma::Expand(s); } catch(const std::invalid_argument&) { rejected=true; }
    Require(rejected,"malformed layout was accepted");
  }
  std::vector<float> weight(255,1e6F);weight[0]=0;weight[1]=0;
  const std::vector<float> hidden{1};
  const auto p=reax::gemma::Readout(hidden,weight,2);
  Require(p==std::vector<float>({0.5F,0.5F}),"readout softmax included unrequested255codes");
  weight[1]=30;
  const auto p2=reax::gemma::Readout(hidden,weight,2);
  Require(std::abs(p2[0]-1.0F/(1.0F+std::exp(30.0F*std::tanh(1.0F))))<1e-10,
          "softcap30 must precede option softmax");
  weight[1]=1;
  const std::vector<float> half_way{1.00390625F};
  Require(reax::gemma::Readout(half_way,weight,2)==reax::gemma::Readout(hidden,weight,2),
          "final hidden must round BF16 ties to even before F32 readout");
  std::cout<<"karpo decision contract: all CPU checks passed\n";
}
