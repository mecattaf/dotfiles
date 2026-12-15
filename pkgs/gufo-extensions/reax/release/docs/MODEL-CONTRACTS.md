# Model contracts

What the `reax-1.4` model does and the files it reads. The numerical policy is in
[QUANTIZATION.md](QUANTIZATION.md).

## Members and precision

- Utopia: Q8_0 on the 410 dense projections, BF16 embedding, FP32 norms and readout,
  quantized at load from the official BF16 safetensors.
- D3-Ultra: the conservative Q8_0 map, quantized at load after the layout transforms.
- Karpo: the official compressed-tensors NVFP4 weights, used as published.

All three members load when the runner is created, largest first, and stay resident.
One pass arena, sized for the largest admitted request, serves the members in turn.

## Request and answer

Requests use the text Choice, Noul and Score forms. The answer mixes the three
members' calibrated probabilities; Choice ties break by lexicographic key, Score is the
expected level index and Noul is P(true). A member that cannot take the input yields
partial coverage with renormalized weights, and the answer says so. A request that does
not fit in memory is refused as a whole; no partial answer is returned for it.

## Files read

The weight files named in `models.lock.json`, read in place from the model directory.
Nothing is written outside the model directory and Gufo's cache.
