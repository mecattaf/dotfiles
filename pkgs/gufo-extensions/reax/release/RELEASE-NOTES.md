# reax 0.1.0 (draft)

First release. REAX-1.4 as a native Gufo decision provider (`reax14`, model `reax-1.4`) for
gfx1151 with Gufo 0.41.0.

- Reads the official `decisionmodels/REAX-1.4` files: Utopia and D3-Ultra quantized to Q8_0
  at load, Karpo's NVFP4 weights used as published.
- All three members stay resident (about 80.5 GiB idle, 92.4 GiB at peak); a request that does
  not fit is refused as a whole.
- `gufo decide` and `gufo serve decision`.
- Measurements and limits: docs/QUALITY.md (to be filled before tagging).
