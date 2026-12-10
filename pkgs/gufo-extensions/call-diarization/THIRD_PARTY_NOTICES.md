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
Native model-file mapping follows Tom's MIT granite-gufo-extension patterns.
These are source adaptations, not dependencies on private host C++ headers.

Microsoft VibeVoice-ASR-HF checkpoint f22241c2062b3b25272bf117397e03d73381037a
is MIT licensed. No model weights are distributed or downloaded by the build.
