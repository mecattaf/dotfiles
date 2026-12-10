// SPDX-License-Identifier: Apache-2.0
// CPU check of Gemma shared-prefix reuse (no HIP). For layouts of every
// shape class, SharedPrefix's segments are checked against Expand, and the
// key ranges of Executor::ForwardDecisionShared (key ends built per segment,
// the WMMA kernel's KeyBounds, cache positions reused by every branch in
// turn) are replayed and compared, row by row and position by position,
// with ForwardDecision of each virtual branch and with the official
// karpo_contract mask. Engine::PassRows and SharedPrefixApplies are checked
// on the same layouts. From the module directory:
//   g++ -std=c++20 -O2 -Wall -Wextra -Werror -Isrc -Isrc/gemma -Isrc/gemma/donor
//     -I<gufo sdk>/include -I<gufo sdk> tests/gemma_prefix_test.cpp
//     src/gemma/decision_contract.cpp -o gemma_prefix_test
#include "engine.hpp"
#include <algorithm>
#include <cstdint>
#include <iostream>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
using reax::gemma::Engine;
using reax::gemma::Layout;
using reax::gemma::SharedPrefix;

void Require(bool yes, const std::string& message) {
  if (!yes) throw std::runtime_error(message);
}

Layout Make(std::uint32_t shared, const std::vector<std::uint32_t>& branches) {
  Layout s;
  for (std::uint32_t r = 0; r < shared; ++r) {
    s.tokens.push_back(static_cast<std::int32_t>(1000 + r));
    s.positions.push_back(r);
    s.segments.push_back(0);
  }
  if (branches.empty()) {
    s.markers.push_back(shared - 1);
    return s;
  }
  for (std::size_t i = 0; i < branches.size(); ++i) {
    for (std::uint32_t j = 0; j < branches[i]; ++j) {
      s.tokens.push_back(static_cast<std::int32_t>(5000 + 100 * i + j));
      s.positions.push_back(shared + j);
      s.segments.push_back(static_cast<std::uint32_t>(i + 1));
    }
    s.markers.push_back(static_cast<std::uint32_t>(s.tokens.size() - 1));
  }
  return s;
}

// AttentionWmma's KeyBounds in a launch's own positions.
struct Bounds { std::uint32_t lo, hi; };
Bounds KeyBounds(bool global, std::uint32_t position, std::uint32_t key_end,
                 std::uint32_t key_limit, std::uint32_t window) {
  const std::uint32_t end = global ? std::max(position + 1, key_end) : position + 1;
  const std::uint32_t hi = std::min(end, key_limit);
  std::uint32_t lo = 0;
  if (!global && position + 1 > window) lo = position + 1 - window;
  return {std::min(lo, hi), hi};
}

// Official engine/karpo_contract.py allowed(), on layout rows.
bool Official(const Layout& s, std::size_t q, std::size_t k, bool global, std::uint32_t window) {
  const bool visible = s.segments[q] == 0 ? s.segments[k] == 0
                                          : s.segments[k] == 0 || s.segments[k] == s.segments[q];
  const long delta = long(s.positions[q]) - long(s.positions[k]);
  return visible && (global || (delta >= 0 && delta < long(window)));
}

// Replays one layer's attention key sets for every layout row, three ways,
// and requires them equal: the shared-prefix forward (positions -> layout
// rows through the cache as written segment by segment), ForwardDecision of
// each virtual branch (virtual rows -> layout rows through source_rows), and
// the official mask. Also requires each branch row's position to be its
// virtual row index, so the kernel's 16-position key tiles hold the same keys.
void CheckKeys(const Layout& s, std::uint32_t window) {
  const auto pass = SharedPrefix(s);
  const auto branches = reax::gemma::Expand(s);
  const auto n = static_cast<std::uint32_t>(s.tokens.size());
  for (const bool global : {false, true}) {
    // Segmented forward: segments in order, each writing cache positions
    // [first_position, first_position + rows) before it attends.
    std::vector<std::int64_t> cache(n, -1);  // position -> layout row
    struct Seg { std::uint32_t first_position, rows, row0; };
    std::vector<Seg> segs{{0, pass.shared_rows, 0}};
    for (std::size_t i = 0; i < pass.branch_rows.size(); ++i)
      segs.push_back({pass.shared_rows, pass.branch_rows[i], pass.branch_first[i]});
    // ForwardImpl's key ends: each segment's virtual end.
    std::vector<std::uint32_t> key_ends;
    for (const auto& g : segs) key_ends.insert(key_ends.end(), g.rows, g.first_position + g.rows);
    Require(key_ends.size() == n, "key ends cover every row");
    std::vector<std::vector<std::uint32_t>> segmented(n);
    for (std::size_t gi = 0; gi < segs.size(); ++gi) {
      const auto& g = segs[gi];
      for (std::uint32_t j = 0; j < g.rows; ++j) cache[g.first_position + j] = g.row0 + j;
      const std::uint32_t key_limit = g.first_position + g.rows;
      for (std::uint32_t j = 0; j < g.rows; ++j) {
        const std::uint32_t row = g.row0 + j, position = g.first_position + j;
        Require(s.positions[row] == position, "segment row keeps its layout position");
        const auto b = KeyBounds(global, position, key_ends[g.row0 + j], key_limit, window);
        for (auto key = b.lo; key < b.hi; ++key) {
          Require(cache[key] >= 0, "segment reads an unwritten cache position");
          segmented[row].push_back(static_cast<std::uint32_t>(cache[key]));
        }
      }
    }
    // ForwardDecision of each virtual branch.
    std::vector<std::vector<std::uint32_t>> expanded(n);
    std::vector<bool> shared_seen(pass.shared_rows, false);
    for (std::size_t bi = 0; bi < branches.size(); ++bi) {
      const auto& v = branches[bi];
      const auto vn = static_cast<std::uint32_t>(v.tokens.size());
      for (std::uint32_t q = 0; q < vn; ++q) {
        const auto b = KeyBounds(global, q, v.global_key_ends[q], vn, window);
        std::vector<std::uint32_t> keys;
        for (auto key = b.lo; key < b.hi; ++key) keys.push_back(v.source_rows[key]);
        const auto row = v.source_rows[q];
        if (row < pass.shared_rows) {
          // Shared rows compute the same in every virtual branch.
          if (shared_seen[row]) Require(expanded[row] == keys, "shared row differs between branches");
          shared_seen[row] = true;
        } else {
          Require(q == s.positions[row], "virtual row index is the layout position");
        }
        expanded[row] = keys;
      }
    }
    for (std::uint32_t row = 0; row < n; ++row) {
      Require(segmented[row] == expanded[row],
              "row " + std::to_string(row) + " keys differ from its virtual branch (" +
                  (global ? "global" : "sliding") + ")");
      std::vector<std::uint32_t> official;
      for (std::uint32_t k = 0; k < n; ++k)
        if (Official(s, row, k, global, window)) official.push_back(k);
      auto sorted = segmented[row];
      std::sort(sorted.begin(), sorted.end());
      Require(sorted == official, "row " + std::to_string(row) + " differs from the official mask");
    }
  }
}

void CheckSegments(const Layout& s) {
  const auto pass = SharedPrefix(s);
  const auto branches = reax::gemma::Expand(s);
  Require(pass.branch_rows.size() == branches.size(), "one segment per branch");
  Require(pass.rows() == s.tokens.size(), "rows are the layout's own");
  std::uint32_t longest = 0, shortest = ~0U;
  for (std::size_t i = 0; i < branches.size(); ++i) {
    const auto& v = branches[i];
    Require(v.shared_rows == pass.shared_rows, "shared rows");
    Require(v.tokens.size() == pass.shared_rows + pass.branch_rows[i], "virtual length");
    Require(pass.markers[i] == v.source_rows[v.marker], "marker is the virtual marker's row");
    for (std::uint32_t j = 0; j < pass.branch_rows[i]; ++j)
      Require(v.source_rows[pass.shared_rows + j] == pass.branch_first[i] + j, "branch rows");
    longest = std::max<std::uint32_t>(longest, v.tokens.size());
    shortest = std::min<std::uint32_t>(shortest, v.tokens.size());
  }
  Require(pass.longest_branch() == longest && pass.shortest_branch() == shortest, "branch extremes");
  const bool applies = shortest >= Engine::kSharedPrefixMinRows;
  Require(Engine::SharedPrefixApplies(s, pass.rows()) == applies, "applies at the layout's rows");
  Require(!Engine::SharedPrefixApplies(s, pass.rows() - 1), "never past the workspace");
  Require(Engine::PassRows(s, true) == (applies ? pass.rows() : longest), "PassRows on");
  Require(Engine::PassRows(s, false) == longest, "PassRows off");
}
}  // namespace

int main() {
  try {
    // Hand cases: shared tails and branches straddling 16-position tiles,
    // one-row branches, a branch longer than the window.
    const std::vector<std::pair<std::uint32_t, std::vector<std::uint32_t>>> cases{
        {3, {2, 3}}, {16, {1, 1, 1}}, {17, {15, 16, 17}}, {100, {1, 40, 7}},
        {1023, {1, 2}}, {1024, {1, 1100}}, {1025, {3, 2, 1}}, {40, {1500, 20}},
        {2000, {33, 17, 1, 64, 5}}};
    for (const auto& [shared, branches] : cases) {
      const auto s = Make(shared, branches);
      CheckSegments(s);
      CheckKeys(s, 1024);
      CheckKeys(s, 3);
      CheckKeys(s, 16);
    }
    // Random layouts: shared 1..3000, 2..45 branches of 1..300 rows.
    std::mt19937 rng(20261210);
    for (int t = 0; t < 60; ++t) {
      const std::uint32_t shared = 1 + rng() % 3000;
      std::vector<std::uint32_t> branches(2 + rng() % 44);
      for (auto& b : branches) b = 1 + rng() % 300;
      const auto s = Make(shared, branches);
      CheckSegments(s);
      CheckKeys(s, t % 2 == 0 ? 1024 : 1 + rng() % 64);
    }
    // Single-question layouts are not shared-prefix layouts.
    const auto single = Make(200, {});
    bool refused = false;
    try { (void)SharedPrefix(single); } catch (const std::invalid_argument&) { refused = true; }
    Require(refused, "single question refused");
    Require(!Engine::SharedPrefixApplies(single, 32768), "single never applies");
    Require(Engine::PassRows(single, true) == 200 && Engine::PassRows(single, false) == 200,
            "single PassRows");
    // Past the 32768-row cap the reuse pass does not apply; per-question passes remain.
    const auto wide = Make(20000, {9000, 9000});
    Require(!Engine::SharedPrefixApplies(wide, 32768) && Engine::PassRows(wide, true) == 29000,
            "over the cap falls back");
    // A short virtual branch keeps the per-question passes.
    const auto narrow = Make(40, {30, 70});
    Require(!Engine::SharedPrefixApplies(narrow, 32768) && Engine::PassRows(narrow, true) == 110,
            "narrow branch falls back");
    std::cout << "gemma shared-prefix layout and key ranges: all CPU checks passed\n";
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "gemma_prefix_test FAILED: " << error.what() << "\n";
    return 1;
  }
}
