# reax 0.1.0

First release. REAX-1.4 as a native Gufo decision provider (`reax14`, model `reax-1.4`) for
gfx1151 with Gufo 0.41.0.

- Reads the official `decisionmodels/REAX-1.4` files: Utopia and D3-Ultra quantized to Q8_0
  at load, Karpo's NVFP4 weights used as published.
- All three members stay resident (78.66 GiB after load, 87.96 GiB at the peak of a 32,768-token pass, measured); a request that does
  not fit is refused as a whole.
- `gufo decide` and `gufo serve decision`.
- Measurements and limits: docs/QUALITY.md .
