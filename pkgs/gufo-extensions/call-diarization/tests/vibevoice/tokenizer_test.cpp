#include "../../src/vibevoice/tokenizer.hpp"
#include <cassert>
#include <cstdlib>
#include <fstream>
#include <iterator>
int main(int argc, char **argv) {
  assert(argc == 3);
  const char* model = argv[1];
  if (std::string_view(model) == "--from-env") {
    model = std::getenv("GUFO_VIBEVOICE_MODEL");
    if (model == nullptr || *model == '\0') return 77;
  }
  gufo::models::vibevoice::Tokenizer tokenizer(model);
  const auto expected = gufo::models::vibevoice::ReadJson(argv[2]);
  for (const auto &row : expected.items()) {
    const auto got = tokenizer.Prompt(row.member_size("audio_tokens"),
                                      row.member_double("seconds"),
                                      row.member_str("context"));
    const auto *ids = row.find("input_ids");
    assert(ids && ids->is_array() && got.size() == ids->size());
    for (std::size_t i = 0; i < got.size(); ++i)
      assert(got[i] == ids->items()[i].as_size());
  }
  const std::vector<std::uint32_t> raw{151644, 77091, 198, 151645};
  assert(tokenizer.Decode(raw, false).find("<|im_start|>") !=
         std::string::npos);
  assert(tokenizer.Decode(raw, true).find("<|im_start|>") == std::string::npos);
}
