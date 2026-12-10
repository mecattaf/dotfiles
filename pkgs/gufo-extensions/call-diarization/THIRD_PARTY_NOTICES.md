This extension uses the installed stable C API of NVIDIA NeMo-Speech.cpp
0.3.1, commit abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8. The runtime and the
minimal SDK contract patch are Apache-2.0; the runtime package preserves its
LICENSE, NOTICE and third-party notices. Its pinned llama.cpp dependency is
MIT. These are separately packaged native dependencies.

NVIDIA's Nemotron 3.5 Transcribe weights are distributed under OpenMDW-1.1.
No weights are included or downloaded by this extension.

The speaker-attributed transcription instruction follows the documented
NeMo-Speech.cpp SALM prompt contract. Gufo is MIT licensed; this extension
uses only its public extension SDK.

The VibeVoice native HIP implementation adapts the dense BF16 decoder,
geometry-independent HIP primitives and hipBLASLt wrapper from Gufo v0.41.0
(06aea4c2a05a199eb053e10a14ec6ee4b858673f), MIT License, Copyright (c) 2026
gufo contributors. The Qwen2.5 bias/no-QK-norm graph, dual causal ConvNeXt audio
encoders and input contract follow Microsoft/Hugging Face's Apache-2.0
Transformers implementation, revision9b339312c742d8f9c48b4afbc8a5d9b28a51e273.
Native model-file mapping follows Tom's Apache-2.0 granite-gufo-extension patterns.
These are source adaptations, not dependencies on private host C++ headers.

Microsoft VibeVoice-ASR-HF checkpoint f22241c2062b3b25272bf117397e03d73381037a
is MIT licensed. No model weights are distributed or downloaded by the build.

Streaming session geometry, prompt and sampling follow Microsoft's MIT
VibeVoice source at 1541f590c7099820f10ea012f48d2399282df69f and its separate
Streaming-7B checkpoint at 60d858b518b4e19d404af3737f848fc185b30177.
The streaming polyphase resampler adapts gufo-extensions/nemotron_asr,
Copyright (c) 2026 mduka, MIT; its full license is in LICENSE.nemotron_asr.
The full Gufo source license is retained in LICENSE.gufo.

Native AOTriton attention and its source dependency recipes adapt Tom's
granite-gufo-extension at bbb2157d8d72182dd72f59cc7f75ba39571609a0,
Apache-2.0. The complete license is retained in LICENSE.granite. The adapter
is modified for Qwen2.5 GQA geometry, head-major retained KV and chunked
prefill. Its separately packaged ROCm AOTriton source library is MIT licensed;
that package preserves its license and exact source/image pins. No Torch or
Python inference runtime is used by this native path.

The optional DFlash2 proposal/cache implementation follows vibevoice.c's
dflash2 branch at 998aafe6cfb4b6960ef1ae66af347eae54d946d4, Copyright (c) 2026
Nikita Davidchuk and vibevoice.c contributors, MIT. Its complete license is
retained in LICENSE.vibevoice_c. The native HIP target verifier preserves
this bundle's own single-token arithmetic; the CUDA/FP16 runtime is not a
dependency. A compatible drafter is separately distributed under MIT at
Ar4ikov/VibeVoice-ASR-DFlash2-Drafter at
795e2a5df698ecf54b99bd629aca50758d062be9.
No drafter weights are distributed or downloaded by the build.
