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
