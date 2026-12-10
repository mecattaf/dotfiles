# Public-run evaluation sets (S2)

`select.py` freezes S-main (860), M (12), L (6), the 44-row P-set and the 2,000-row parity extra from the published
REAX 1.4 public run (see the module docstring for the algorithm and seed). `manifests/` holds ids and hashes only.
Request and official-reference JSONL are third-party benchmark text and live only in
`/tmp/reax-gpu-qualification/data` and the NAS Library
(`/mnt/nas/models/weights/reax-native-reference-fixtures/decision-index-run-2dcfac7b/frozen-sets`).

`probes/` and `token_parity.py` implement the CPU token-count parity against the official per-part counts; the
receipt is `pkgs/gufo-extensions/reax/evidence/gpu/s2-token-parity.json`. `probes/build_probes.sh` is the exact
build used on strix-coordinator (paths are that host's staging layout).
