# Third-party notices

This extension is an independent port. It is not made, endorsed or supported by
decisionmodels, MachinePulse, vLLM Semantic Router, utopia-lab, Google or the Gufo
project. Its own source is MIT (see `LICENSE`). Everything below is third-party
material and keeps its own licence; the texts are in `LICENSES/` (see
`LICENSES/README.txt` for which file is which).

## Source code

| Material | Where | Upstream and pin | Licence |
| --- | --- | --- | --- |
| Gemma 4 engine donor | `src/gemma/donor/`, with local changes to `hip/executor.*`, `hip/device_model.*` and the NVFP4 path | `gemma4-gufo-extension` at `a71716a9d739a000157202b603dd337272265db5` (0.2.2); its record is `src/gemma/donor/VENDORED.md` | MIT: `LICENSES/gemma4.txt`; the copied Gufo kernel notice is `LICENSES/gufo-gemma4.txt` |
| Inkling `dq_nv16` NVFP4 decode | the packed NVFP4 GEMM in `src/gemma/donor/hip/nvfp4_gemm.*`, written after Gufo's built-in Inkling 2 Mini provider (`dq_nv16`, F16-WMMA prefill) | Gufo 0.41.0, `src/models/inkling2` | MIT, Copyright (c) 2026 Gufo contributors; the notice is `LICENSES/gufo-gemma4.txt` and each file header names what it follows |
| Qwen tokenizer and D3 HIP kernels | `src/d3/engine.hip`, `src/d3/half.hip`, `src/d3/half.hpp`; tokenizer through Gufo's `qwen_family` | `pplx-decider-gufo-extension` at `ec304ff66d123e4a65353a1046555012a98ecbcf` | MIT: `LICENSES/pplx-decider.txt` and `LICENSES/pplx-decider-NOTICE.txt` |
| REAX Engine decision contract | `src/gemma/protocol.*`, `src/gemma/decision_contract.*`, `src/d3/protocol.*`, `src/core.*` | `reaxlabs/reax-engine` at `2cccfee650459a3f49fdf33cef1080ac12ac55f6`; the Karpo contract follows MachinePulseAI's published Apache-2.0 contract | MIT: `LICENSES/reax-engine.txt`; the files ported from Apache-2.0 sources keep their `Apache-2.0` SPDX line and `LICENSES/Apache-2.0.txt` |
| Gufo public headers | included at build time from the Gufo SDK | Gufo 0.41.0 (API 0.3.76) | MIT, not copied into this repository. The experimental and family headers used are listed in `docs/HEADERS.md` |

## Model weights (not redistributed)

No weights are in this repository. `gufo model install reax-1.4` downloads the
files pinned in `models.lock.json` from Hugging Face. The upstream `LICENSE`,
`NOTICE`, `ATTRIBUTION.md` and `UPSTREAMS.json` are installed beside the weights.

| Component | Pin | Licence |
| --- | --- | --- |
| REAX-1.4 release (the combined work) | `decisionmodels/REAX-1.4` at `5fe7ccea482bc7d63c65296eae1df5763ce04564` | Apache-2.0, "subject to the preserved upstream licences and notices" |
| Utopia (`utopia-lab/utopia-r2-v1`), part `part-utopia` | revision `ee021e64` | Apache-2.0 |
| Karpo (`machinez/karpo-decision-31B-NVFP4`), part `part-karpo` | revision `2ab6b034` | Apache-2.0; a modified Gemma 4 31B-it, itself Apache-2.0 |
| D3-Ultra (`vllm-sr/d3-ultra`), part `part-d3u` | revision `3ac9ff15` | Apache-2.0; Qwen lineage (the exact Qwen base version is not stated upstream and is not claimed here) |

The weights are used as published. This extension quantizes Utopia and D3-Ultra
to Q8_0 in memory at load; it writes no derived weight file.

The licence of each pinned file was compared with the file in the pinned revision.
The per-file hashes are the `sha256` fields of `models.lock.json`.
