# Granite Docling V2: DocLang page conversion on strix-coordinator

Tom, 2026-12-03: "let's also get https://huggingface.co/ibm-granite/granite-docling-v2-2b
installed  this produces https://doclang.ai/ a new format" and "adding models should
use the regular route (NAS downlod, run on Strix halo as inference)".

This is a trial runtime. Nothing here serves a route or replaces an academic OCR
output. Outputs stay in staging until Tom rules on DocLang.

## Weights: the regular route

The catalog row is in `lib/document-models.json`:

- `granite-docling-v2-2b-bf16` at revision `1a542535d21bf6cc423f9b0fa96e94641b65217a`

It is a Transformers snapshot without the README images. Small-file hashes
were checked against Hugging Face's git blob ids. The `model.safetensors` and
`tokenizer.json` oids are the LFS sha256.

The 2B is in the strix-coordinator wanted set (`hosts/strix-coordinator/default.nix`),
so a switch to this branch keeps it out of `local-models-prune`.
Tom removed the 500M from scope on 2026-12-04; it has no acquisition row or
runtime option. Existing weights and benchmark evidence are retained.

Acquisition and loan, as run on 2026-12-03, needed no switch:

```sh
# NAS, as tom: a scoped manifest from the worktree, then the live library-fetch
nix eval --json --impure --expr 'let lib = (builtins.getFlake "nixpkgs").lib;
  catalog = import ./lib/local-models.nix { inherit lib; };
  ms = import ./lib/model-store.nix { inherit catalog lib; };
  in ms.manifestFor [ "granite-docling-v2-2b-bf16" ]' > manifest.json
LIBRARY_FETCH_MANIFEST=$PWD/manifest.json library-fetch      # sha256-verified, never deletes

# strix-coordinator: the same manifest, borrowed into /var/lib/local-models
sudo env LOCAL_MODELS_MANIFEST=/var/tmp/granite-docling/borrow-manifest.json local-models-borrow --dry-run
sudo env LOCAL_MODELS_MANIFEST=/var/tmp/granite-docling/borrow-manifest.json local-models-borrow --yes
```

Until strix-coordinator is switched to a configuration that wants this id,
the borrow audit prints `AUDIT would prune` for its directory. This is
expected. Nothing runs prune on its own.

## Runtime: Transformers on the gfx1151 ROCm torch

`pkgs/granite-docling` (exported as `.#granite-docling`) is a batch converter. It
uses Hugging Face Transformers 5.23.0, the first release with the
`granite_docling` architecture (huggingface/transformers #49012). It runs on the
D3 torch bundle (`.#d3-torch-rocm`: torch 2.13.0, ROCm 10.1.0), which the host
already runs.

The pinned PyPI wheels are:

| Package | Version | Why it is pinned |
|---|---|---|
| transformers | 5.23.0 | nixpkgs has 5.5.4, which lacks the architecture |
| huggingface-hub | 1.33.0 | transformers checks the version at import |
| tokenizers | 0.23.1 | transformers checks the version at import |
| docling-core | 2.109.0 | DocLang to Markdown/JSON deserializer |
| doclang | 0.10.1 | reference XSD and Schematron validator (Saxon/C backend from nixpkgs) |

The converter follows the model card's recipe:

- PDF pages are rendered by pypdfium2 at 144 DPI.
- The prompt is the bare `<doclang>`. Any exact task prompt can be given with `--prompt`.
- Decoding is greedy and keeps special tokens.
- The model is read from `/var/lib/local-models`. The Hub is never contacted.

Validation calls the reference toolkit with `allow_empty_namespace`, because the
model writes DocLang in its token form (`<doclang>` with no `xmlns`).

### Why not a Gufo extension (yet)

A Gufo extension is the right end state: it would give one endpoint, Gufo's
scheduler, and docling's API engine as a client. It was not the best
implementation for this pass, for these reasons:

- **Size of the port.** The extension must reproduce SigLIP2, pixel-shuffle and
  DeepStack, the exact tiler, the Granite decoder's scaling factors with its
  separate output head, and the MTP drafter. The vendored qwen3-embedding
  extension, the closest precedent, has no vision and no decoding.
- **Engine version.** Gufo can load a model directory only from extension API
  0.3 (Gufo v0.39.0). Using it needs a third isolated Gufo input. The fleet's
  `gufo` input is v0.22.0.
- **Serving needs a switch.** A llama-swap route only exists after a switch.
  Without groups, loading that route would unload Flash-Next.
- **The real gate.** An extension is acceptable only if its greedy output
  matches this Transformers output token for token on a fixed page set. That
  reference now exists: `granite-docling convert` output is byte-reproducible at
  batch 1.

vLLM main has the architecture and MTP, but it has no gfx1151 wheel and would
have to be built from source. The llama.cpp support (#33607) is an unmerged PR
tested on CPU only.

## Running it

```sh
# build (lands on strix-coordinator through the SSH builder) and pin it durably
nix build .#granite-docling
ssh strix-coordinator nix-env -p ~/.local/state/nix/profiles/granite-docling --set <store path>

# on strix-coordinator: a job list is one PDF per line, optionally TAB and pages (1-3,7)
systemd-run --user --unit=granite-docling-<name> --collect -p MemoryMax=24G \
  ~/.local/state/nix/profiles/granite-docling/bin/granite-docling convert \
  --jobs /var/tmp/granite-docling/runs/<name>/jobs.tsv \
  --out /var/tmp/granite-docling/runs/<name>/granite-docling-v2-2b [--batch 8]
journalctl --user -fu granite-docling-<name>      # progress
systemctl --user stop granite-docling-<name>      # stop; a rerun skips finished pages
```

Outputs go to `<out>/<pdf sha256>/<page:06d>.dclg`, with `.md` and `.json`
derived beside each file. `<out>/receipts.jsonl` holds one line per page with
timings, tokens, finish reason, validation and hwmon temperatures.
`<out>/run.json` records the environment.

`/mnt/nas/documents` is read-only from strix (it mounts the NAS's read-only
NFSv4 root), so runs write to `/var/tmp/granite-docling/runs/`. That directory
survives a reboot and ages out after 30 days. The NAS pulls finished runs into
`/mnt/nas/documents/academic/drain-runs/strix/compute/granite-docling-*/` with
`rsync -a strix-coordinator:/var/tmp/granite-docling/runs/<name>/ <dest>/`.

Before a run, check that `curl -s http://strix-coordinator:8731/running` is
empty and that no other GPU job is running. With Flash-Next loaded, the host has
about 34 GB free. The 2B peaks at 4.7 GiB at batch 1 and 8.4 GiB at batch 8.

## Measured on 2026-12-03 (strix-coordinator, Radeon 8060S)

These are single runs on 3 to 8 pages of one APA paper and one ocr-bench page,
so they are speed evidence, not a quality benchmark. The runs are staged in
`/mnt/nas/documents/academic/drain-runs/strix/compute/granite-docling-install-smoke-20261203/`.
The 500M measurements below are historical; that model is no longer in scope.

| Model, batch | s/page | Decode tok/s per page | Valid DocLang |
|---|---:|---:|---:|
| 2B, 1 | 47.1 | 33 to 36 | 3 of 3 |
| 2B, 4 | 21.9 | 17 to 23 | 2 of 4 |
| 2B, 8 | 17.2 | 8 to 15 | 7 of 8 |
| 500M (router), 1 | 21.8 | 70 to 91 | 2 of 4 |

In a batch, a page's decode rate is its token count divided by the whole
batch's decode time, so short pages in long batches read low.

- **Prompt and first token.** Prompts are 3,368 tokens (13 tiles of 256). The
  first token arrives after about 1.3 to 1.5 s once warm.
- **Batching changes tokens.** Batches above 1 are not token-identical to batch
  1. On one page, a regression-table row lost an empty cell, which made the
  table non-rectangular. Batch 1 is the reference.
- **Static cache is slower.** Transformers' static KV cache ran at 12 to 15
  tok/s, slower than the dynamic cache, because attention covers the whole
  preallocated cache.
- **Invalid output is non-rectangular tables.** Every invalid page except one
  failed DocLang's rectangular-table Schematron rule. The exception was a 500M
  page with a tag mismatch, which also fails XML parsing. Page 5 of the paper
  fails for both models. This is output quality for the benchmark to score, not
  a runtime fault.
- **Thermals.** During the batch-1 run, CPU Tctl reached 99 °C with the package
  at about 100 W. Under Flash-Next OCR on Nov 15 it was 87.6 °C. Long runs
  should watch the `thermal` field in the receipts.
