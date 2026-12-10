# Native Gemma decision preparation

The actual backbone/executor donor is
`franzmoca/gemma4-gufo-extension` at
`a71716a9d739a000157202b603dd337272265db5` (version 0.2.2, MIT).
The two `donor/hip/executor.*` files are modified copies of that revision.
All other donor kernels, normalization, RoPE, projection and weight-binding
operations remain the donor's code. Preserve its LICENSE and LICENSES/gufo.txt.
This current donor revision is distinct from the extension registry's earlier
reviewed revision; no claim that every current donor change was registry reviewed
is made here.

Protocol/layout and attention rules are ported from REAX Engine
`2cccfee650459a3f49fdf33cef1080ac12ac55f6`, `engine/karpo_contract.py` (MIT
and Apache-2.0 notices). That code follows MachinePulseAI/karpo-decision's
published Apache-2.0 model/runtime contract. Source token goldens use release
`decisionmodels/REAX-1.4@5fe7ccea482bc7d63c65296eae1df5763ce04564` and record
their own exact source-file digests. Native JSON description is supplied by
the shared REAX core, not a second serializer.

This package is preparation. It changes no NixOS service or production route.
No GPU inference was run. The actual wrapper/executor/attention units and
Member/renderer units compiled for gfx1151 against pinned Gufo 0.41.0.
The independent original segmented-mask scalar oracle agrees with the native
virtual ranges across four attention/residual/nonlinear layers. The original
three and expanded twelve official token/layout cases match exactly, including
Unicode, escaped special tokens and typed JSON numeric values.

The donor internally converts BF16 projections to binary16 and uses binary16
KV/activation paths. K's published NVFP4 weights must first pass the explicit
converter; its decoded weight path is W4A16 and differs from the release's
NVIDIA W4A4 kernels. The final normalized hidden is explicitly rounded BF16
ties-to-even and promoted to F32 for the byte-preserved dedicated readout.
None of these structural/CPU checks establishes GPU numerical parity, quality,
memory fit, latency or a qualified precision choice.
