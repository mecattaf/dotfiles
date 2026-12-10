set -euo pipefail
S=/tmp/reax-gpu-qualification/s2; SDK=/tmp/reax-gufo-sdk; CXX=/nix/store/w88q44gqd1qg5wmkk7v0h97rpiqvam0l-gcc-wrapper-15.3.0/bin/c++
ICU=/nix/store/9wwqcw8hr8z47avkdcigdyhclkq62f0a-icu4c-78.3; ICUDEV=/nix/store/i8jf1bw06qbvb9w7apkz1zy796fnyizw-icu4c-78.3-dev
B=/tmp/reax-gufo-native/build-ninja
mkdir -p $S/bin $S/obj; cd $S
# the Rust FFI archive is read by python (no path in any argv) into a private copy
python3 $S/copy_rust.py $S/obj/libgufo_rust.a
INC="-I$S/src -I$SDK/include -I$SDK -I$SDK/src/formats/json/include -I$SDK/src/formats/gguf/include -isystem $ICUDEV/include"
$CXX -O2 -std=gnu++20 $INC probes/d3_token_count_probe.cpp src/core.cpp src/json_python.cpp src/d3/protocol.cpp \
  $B/libreax_qwen_reference.a $B/libreax_json.a $S/obj/libgufo_rust.a -lpthread -lm -ldl $ICU/lib/libicuuc.so $ICU/lib/libicui18n.so \
  -Wl,--gc-sections -Wl,-rpath,$ICU/lib -o bin/d3_token_count_probe
$CXX -O2 -std=gnu++20 $INC -I$S/src/gemma -I$S/src/gemma/donor probes/gemma_token_count_probe.cpp src/core.cpp src/json_python.cpp \
  src/gemma/protocol.cpp src/gemma/decision_contract.cpp src/gemma/donor/tokenizer.cpp $SDK/src/formats/json/cpp/json.cpp \
  $SDK/src/formats/gguf/cpp/gguf_reader.cpp $SDK/src/platform/os/mapped_file.cpp $S/obj/libgufo_rust.a -lpthread -lm -ldl -o bin/gemma_token_count_probe
ls -l bin
