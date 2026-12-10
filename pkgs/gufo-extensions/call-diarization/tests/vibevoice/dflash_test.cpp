#include <algorithm>
#include <chrono>
#include <fstream>
#include <iostream>

#include "../../src/vibevoice/dflash_model.hpp"

namespace d = gufo::models::vibevoice::dflash;
void Require(bool condition) {
  if (!condition)
    throw std::runtime_error("DFlash2 acceptance contract failed");
}
int main(int argc, char** argv) {
  try {
    const std::vector<std::uint32_t> draft{11, 12, 13};
    const auto full =
        d::Accept(draft, std::vector<std::uint32_t>{11, 12, 13, 14}, 9);
    Require(full.emitted == std::vector<std::uint32_t>({11, 12, 13, 14}) &&
            full.committed_rows == 4 && full.accepted_proposals == 3 &&
            !full.incomplete);
    const auto reject =
        d::Accept(draft, std::vector<std::uint32_t>{21, 12, 13, 14}, 9);
    Require(reject.emitted == std::vector<std::uint32_t>{21} &&
            reject.committed_rows == 1);
    const auto middle =
        d::Accept(draft, std::vector<std::uint32_t>{11, 22, 13, 14}, 9);
    Require(middle.emitted == std::vector<std::uint32_t>({11, 22}) &&
            middle.committed_rows == 2);
    const auto eos =
        d::Accept(draft, std::vector<std::uint32_t>{11, 151643, 13, 14}, 2);
    Require(eos.emitted == std::vector<std::uint32_t>({11, 151643}) &&
            eos.reached_eos && !eos.incomplete && eos.committed_rows == 2);
    const auto budget =
        d::Accept(draft, std::vector<std::uint32_t>{11, 12, 13, 14}, 2);
    Require(budget.emitted == std::vector<std::uint32_t>({11, 12}) &&
            budget.incomplete && budget.committed_rows == 2 &&
            budget.accepted_proposals == 2);
    const auto proposed_eos =
        d::Accept(std::vector<std::uint32_t>{11, 151643, 13},
                  std::vector<std::uint32_t>{11, 151643, 13, 14}, 9);
    Require(proposed_eos.reached_eos && proposed_eos.accepted_proposals == 2 &&
            proposed_eos.committed_rows == 2 && !proposed_eos.incomplete);
    bool rejected = false;
    try {
      (void)d::Accept(draft, std::vector<std::uint32_t>{11, 12, 13}, 9);
    } catch (const std::invalid_argument&) {
      rejected = true;
    }
    Require(rejected);
    if (argc == 2) {
      const auto model = std::filesystem::absolute(argv[1]);
      const auto files = d::LoadFiles(model);
      const auto vocab = d::ReadVocabulary(files->Find("draft_vocab"));
      Require(files->TensorCount() == 82);
      Require(vocab.size() == d::kDraftVocabulary);
      Require(std::find(vocab.begin(), vocab.end(), 151645) != vocab.end());
      Require(std::find(vocab.begin(), vocab.end(), 151643) == vocab.end());
      const auto flat =
          std::filesystem::temp_directory_path() /
          ("vibevoice-dflash-flat-" +
           std::to_string(
               std::chrono::steady_clock::now().time_since_epoch().count()));
      Require(std::filesystem::create_directory(flat));
      struct Cleanup {
        std::filesystem::path path;
        ~Cleanup() {
          std::error_code ec;
          std::filesystem::remove_all(path, ec);
        }
      } cleanup{flat};
      // Native component materialization can share a directory with a target
      // config. Single-file mode must validate its own tensors, not that
      // config.
      std::filesystem::create_symlink(model / "model.safetensors",
                                      flat / "draft.safetensors");
      std::ofstream(flat / "config.json")
          << "{\"model_type\":\"vibevoice_asr\"}";
      const auto single = d::LoadFiles(flat / "draft.safetensors");
      Require(single->TensorCount() == 82 &&
              d::ReadVocabulary(single->Find("draft_vocab")) == vocab);
      rejected = false;
      try {
        (void)d::LoadFiles(flat);
      } catch (const std::invalid_argument&) {
        rejected = true;
      }
      Require(rejected);
      rejected = false;
      try {
        (void)gufo::models::vibevoice::ModelFiles::OpenSingleSafetensors(
            flat / "draft.safetensors", {});
      } catch (const std::invalid_argument&) {
        rejected = true;
      }
      Require(rejected);
      // A structurally valid but unrelated safetensors file cannot become a
      // drafter just because a target config is next to it.
      std::string header =
          "{\"draft_vocab\":{\"dtype\":\"I32\",\"shape\":[1],\"data_offsets\":["
          "0,4]}}";
      while (header.size() % 8)
        header += ' ';
      {
        std::ofstream out(flat / "unrelated.safetensors", std::ios::binary);
        const std::uint64_t size = header.size();
        const std::uint32_t zero = 0;
        out.write(reinterpret_cast<const char*>(&size), 8);
        out << header;
        out.write(reinterpret_cast<const char*>(&zero), 4);
      }
      rejected = false;
      try {
        (void)d::LoadFiles(flat / "unrelated.safetensors");
      } catch (const std::invalid_argument&) {
        rejected = true;
      }
      Require(rejected);
    }
    std::cout << "DFlash2 target-prefix/bonus, EOS, budget and vocabulary "
                 "contracts PASS\n";
    return 0;
  } catch (const std::exception& e) {
    std::cerr << e.what() << "\n";
    return 1;
  }
}
