# Decoder precision control

This compares decoder precision on fixed audio, prompts, decoding options and
the same native binary. It does not establish universal noninferiority.

The official GGUF tree at `6a0b4021f8a4d09d2cbc48ef27193564b0c21510`
contains IQ4_NL and NVFP4 decoders, not a BF16 or Q8_0 decoder. The source
checkpoint, configuration and tokenizer are pinned in
`precision-source-lock.json` at official revision
`16ec754cea39dacada9cf72aa512a47618e5e761`. The NAS native acquisition verified
all eleven files, including the 67,496,013,734-byte safetensors checkpoint.

`precision_convert.py` calls the pinned NVIDIA HF staging/converter and native
llama.cpp quantizer; it implements no tensor conversion or quantization math.
BF16 retains native-required F32 tensors. Quantized profiles use NVIDIA's native
tensor rules: dense Q8_0, BF16 embeddings/output, with routed experts either
IQ4_NL or Q8_0. The files retain the vendor MTP head (53 blocks, one nextn
prediction layer); MTP inference remains disabled. The original shipped IQ4
artifact remains separate; exact comparison below documents its relationship
to the source-derived control.

A header-only audit of public AtomicChat Q8 at
`dbd06c5cad7a2f33c8e06be2fb3ef814dbd9aa59` found the same source pair ID and
417 tensors, but a different precision profile: 173 Q8_0, 243 F32 and one BF16
tensor. Its embeddings/output and nextn projection are Q8_0, and its tokenizer
metadata digest differs. It cannot inherit this control's provenance or quality
claim from the matching encoder alone. Only a verified 16 MiB HTTP range was
acquired; the sparse header fixture is explicitly marked unusable for inference.

The native source checkpoint ID is `0b5820fad1103208f65895b586bd65d2`, whereas
the shipped GGUF pair uses `6942838dfde721a612b0bc7f8a49c374`. Native pairing
checks are preserved. `precision_encoder_control.py` regenerated the sidecar:
all 886 tensor names, types, shapes and exact payloads match the shipped F16
encoder; only the checkpoint-ID metadata differs. The regenerated encoder SHA
is `4221029c8a565c4a80c507ffa760c716e595acf663f9f4273ce69910050e7ba2`.
The comparison receipt is required by decoder conversion. Plan v2 records this
amendment without replacing the initial frozen plan or changing inference
options.

The regenerated BF16 decoder is 65,852,184,032 bytes, SHA256
`260c518c811d1daac14800c24a06298f81a9b809919b30cf9c64243dfddfc3ec`.
It has 174 BF16 and 243 F32 tensors. Comparing the shipped decoder's 247
BF16/F32 tensors found 224 exact matches; the other 23 are `ssm_a` tensors
produced by native `-exp(A_log)`. Only 159 of their 1,472 values differ, each
by exactly one FP32 ULP (maximum relative difference 1.148e-7). This is not a
bit-identical decoder conversion. All 122 shipped dense Q8 tensors match the
source-derived Q8 decoder exactly. The matched quality controls therefore use
source-derived IQ4/Q8/BF16, keeping those SSM values fixed.

The Q8 control is 35,678,792,672 bytes, SHA256
`759b37a0360b54247997d17a5f0cf718e6c75c56adadff769750830168b47315`:
170 Q8_0, 243 F32 and four BF16 tensors. Canonical controls and their separate
native conversion/archive receipts are under the NAS weights IDs
`nemotron-3.5-transcribe-{bf16,q8-0}-reference`.

Conversion uses four CPU cores, nice 19, hidden GPU devices, runtime-test and
a native systemd scope with MemoryMax/MemorySwapMax. The converter's default
lazy direct writer is used (`use_temp_file=false`, `eager=false`), avoiding a
second full spool. Read-only NFS exports remain unchanged. A bounded temporary
RAM filesystem holds output until NAS pulls and verifies the sealed artifact;
the RAM copy is removed before large GPU loading. Source and permanent output
live on the NAS. Per-phase requests, stdout/stderr, exact argv, versions,
tensor-type counts, SHA256 and native cgroup counters remain with the artifacts.

`precision_compare.py` compares stored tensor bytes through pinned gguf-py.
Selected original types allow checking unchanged BF16/F32 tensors and dense Q8
tensors separately. Full comparison also requires equal tensor inventories.
Four CPU tests check identical data, changed data, extra tensors and empty
type selection.

Paired inference uses native strict GPU proof for both encoder and decoder,
context 32768, empty extra prompt, English, temperature zero and the same
duration-derived output budget. Native speaker activity comes from the fixed
encoder: exact segment-array agreement and DER are checked, but transcript
compression quality is assessed through cpWER/tcpWER, completion, unaligned
words and point timestamps. Identical DER alone does not establish equal
transcription quality. No reference-specific parameter tuning is permitted.

Plan v3 records the combined packaged Gufo binary selected before any precision
GPU run, equally for every profile. `precision_http_pair.py` keeps one finite
owned server per profile and sends independent overlap/whole requests, with
900-second startup allowance and separate startup/inference measurements.
Native SALM resets per-audio request, recurrent sequence and speaker states;
its shared prompt cache retains only identical text prefixes. Fixture caches
and raw results remain independent. Three CPU tests check single-server reuse
and reject mismatched archive digests or native source pair IDs. The configured
producer revision binds launcher/native executable, model, encoder, official
HF source and frozen producer source digests.

All six matched decoder requests completed and passed the producer's actual
encoder/decoder GPU proof gate. The fixed encoder found four speakers with full
input coverage in every case. The results are:

| Decoder | Crop cpWER / tcpWER | Whole cpWER / tcpWER | Peak GTT counter |
| --- | --- | --- | --- |
| IQ4_NL | 17.0423% / 18.5915% | 10.8556% / 13.3057% | 22.826 GB |
| Q8_0 | 16.7606% / 18.3099% | 11.2326% / 13.6072% | 37.513 GB |
| BF16 | 16.6197% / 18.0282% | 11.4587% / 13.7203% | 66.463 GB |

Zero-collar DER was 29.3605% on the crop for every decoder and 21.4736% on the
whole for IQ4/Q8, versus 21.4726% for BF16. The whole BF16 activity differed only
at three 10 ms boundaries in two final intervals; it was not bit-identical.
The secondary ±250 ms protocol was identical for every profile: 22.7258% crop,
13.7425% whole. Overlap was included in both protocols.

These observations support retaining IQ4_NL as the practical default: it had
the lowest whole-recording word error and the smallest GPU memory footprint.
Higher precision improved the crop by two or three word errors, but did not
improve both fixtures. Since the crop is contained in the whole recording,
this is one meeting, not independent samples or universal noninferiority proof.
NAS startup was measured separately; CPU conversion/build activity and cache
state differed, so the timings do not establish isolated causal speed ratios.

The source-derived IQ4 has SHA256
`4bfe4655e88644c30ffab2376c6a0c8a0bf1ed083a65cd4924505ddc5f81b2c6`.
Its 394 unchanged tensors, including all 48 IQ4 expert and 122 dense Q8 tensors,
match the official decoder byte-for-byte; only the 23 SSM-A tensors differ by
the previously reported one-ULP conversion rounding. The only metadata
difference is the legitimate source checkpoint ID.

The optional encoder diagnostic uses the converter's existing `f32` mode,
with 885 F32 tensors and one native-required F16 tensor,
`diar.head.subpixel_upsample.weight`. It is not a pure F32 implementation.
Its 3,134,561,120-byte sidecar has SHA256
`0053fb9fc78e620d7efa469a193d04a3b00fa80d39eeaebd8cb60cc51311dc4d`
and the legitimate `0b5820...` checkpoint ID. All 628 unchanged-storage tensors
match the F16 control exactly. Among 732,075,520 values in the 258 promoted
matrices, 88,861 differ after F16 promotion (0.0121%), with maximum absolute
difference 2.980232e-8. These are storage comparisons, not accuracy results.

The diagnostic uses the native explicit encoder-path option, preserving the
native decoder/encoder checkpoint check. It performs no decoder generation
and reports no word metrics. The same native CallHome postprocessor and fixed
whole/heldout references must be used for DER; unchanged words must not be
presented as a new end-to-end ASR quality measurement.

Both encoder-only F32-mode runs completed with actual encoder GPU execution
verified and decoder execution explicitly false. The same SDK hash and audio
hash were checked against the earlier F16 posterior receipts. Results were:

| Fixture | F16 DER / ±250 ms | F32-mode DER / ±250 ms |
| --- | --- | --- |
| ES2004a whole | 21.4736% / 13.7425% | 21.4893% / 13.7636% |
| IS1009a heldout 600 s | 24.6152% / 16.4040% | 26.0992% / 17.8373% |

Both found four speakers with full coverage. Raw posterior mean absolute
differences were 0.000653 and 0.005195 (maximum 0.260 and 0.808); the global
reference speaker mappings were unchanged. Tiny storage differences therefore
must not be described as identical inference. The native mode changes storage
and arithmetic and retains one F16 convolution tensor. This diagnostic found
no DER benefit from switching to F32 mode and supports retaining F16 for the
current default; it does not measure new full-ASR word quality or prove
universal equivalence to the original framework implementation.

Machine-readable summaries are `precision-results-v3.json` and
`precision-encoder-results-v3.json`. Immutable raw responses, scores, genuine
posteriors and runtime receipts are archived on NAS under
`/mnt/nas/models/benchmarks/gufo-diarization/precision-v3-r1` (audio excluded;
exact input hashes and public fixture manifests are retained).
