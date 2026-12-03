# Granite Vision on AMD Loom

Tom, 2026-12-03: "granie vision with amd loom, yes. on nixos. this should not
be difficult to do. adding models should use the regular route (NAS downlod,
run on Strix halo as inference)".

IBM Granite Vision 5.0 4B answers as the model `granite-vision-5.0-4b` on the
fleet endpoint `http://strix-coordinator:8731`. llama-swap starts AMD Loom's
`loom-serve` when a request names the model. That request unloads whatever
other model was loaded, and Loom is unloaded after 600 idle seconds. It is a
vision-language model for charts, cropped tables, key-value extraction and
image questions. It is not a page converter.

| Part | Where |
| --- | --- |
| Catalogue row `granite-vision-5.0-4b-loom` | [`lib/vision-models.json`](../lib/vision-models.json) |
| Engine, AMD Loom 0.3.0 (`hrx-loom`) | [`pkgs/hrx-loom`](../pkgs/hrx-loom/default.nix), `nix build .#hrx-loom` |
| llama-swap route | [`modules/granite-vision.nix`](../modules/granite-vision.nix), enabled on strix-coordinator only |

## What the row holds

The row is one directory that `loom-serve` reads as it is, 3,269,333,872
bytes in 22 files, each pinned by size and sha256:

- loom-fun's Loom package for this model,
  `loom-fun/ibm-granite-granite-vision-5.0-4b-loom` at `83ee802`. It contains
  the `model.json` card, its lock, the `.loom` programs and the tokenizer.
  It was built for hrx-loom 0.3.0 and has GPU programs for gfx11 and gfx12
  only, so it has no NPU or Vulkan path.
- The unmodified Q4_K_M GGUF and F16 projector the card names, from
  `loom-fun/granite-vision-5.0-4b-GGUF` at `6b70f60`. They sit at the
  card's `parameter/` paths, and the file `url` fields in the row point at
  that second repository. Their sizes and sha256 are the ones in
  `model.json.lock`. The GGUFs are a llama.cpp `1f1e6cb` conversion of
  `ibm-granite/granite-vision-5.0-4b` at `3f33665`.

`loom-serve` reads only local files. It does not follow the card's
`origins` or check its lock; `library-fetch` and `local-models-borrow` check
every byte instead. The package installs no `loom-fetch`.

## After the merge

```sh
# 1. NAS: bring main into the checkout and switch, then fetch the new row
#    into the Library (about 3.3 GB).
cd ~/mecattaf/dotfiles && git pull --ff-only
sudo nixos-rebuild switch --flake .#nas
sudo systemctl start library-fetch
journalctl -u library-fetch -b --no-pager | grep granite-vision

# 2. strix-coordinator: deploy from the NAS with the flake's pinned
#    deploy-rs (`deploy .#strix-coordinator`). deploy-rs runs
#    `nix flake check` first unless given --skip-checks. Like any
#    llama-swap route change, this restarts llama-swap and unloads its
#    loaded model.
nix run --inputs-from . deploy-rs -- .#strix-coordinator

# 3. strix-coordinator: borrow the loan.
ssh -t strix-coordinator sudo local-models-borrow --dry-run
ssh -t strix-coordinator sudo local-models-borrow --yes

# 4. Run: the first request loads the model (programs are compiled at load).
curl -s http://strix-coordinator:8731/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"granite-vision-5.0-4b","messages":[{"role":"user","content":"Hello"}],"max_tokens":64}'
```

An image goes in an OpenAI-style `image_url` part as a PNG or JPEG data URL,
before the text:

```sh
img=$(base64 -w0 chart.png)
jq -n --arg img "data:image/png;base64,$img" --arg q "$(cat prompt.txt)" '{
  model: "granite-vision-5.0-4b", max_tokens: 2048, temperature: 0,
  messages: [{role: "user", content: [
    {type: "image_url", image_url: {url: $img}},
    {type: "text", text: $q}]}]}' |
  curl -s http://strix-coordinator:8731/v1/chat/completions \
    -H 'Content-Type: application/json' -d @- | jq -r '.choices[0].message.content'
```

The card's preset allows 4 concurrent requests, a 131,072-token context and
4,096 output tokens.

## Prompts

IBM's chat template turns the tags `<chart2csv>`, `<chart2summary>`,
`<chart2code>`, `<tables_html>` and `<tables_otsl>` into fixed task prompts.
The Loom card keeps its chat format as plain fields, and none of those
prompts appear in the package. The tags are therefore probably passed
through as literal text; this has not been tested. Send the full task prompt
instead. The prompts are in `chat_template.jinja` of
`ibm-granite/granite-vision-5.0-4b` at `3f33665`. Prompts are in English. For
charts in a PDF, crop them at 288 dpi.

## Not verified on this host

As of 2026-12-03, no request has been served here. The package builds, and
`loom-serve --version` reports `0.3.0 (commit e2c41a7…)`, the v0.3.0 tag.
The first request is also the first test of three things:

- Loom's own amdgpu/KFD driver (libamdf) on this host's kernel.
- The llama-swap sandbox, which Loom shares with Gufo and D3.
- The card's `--pool_backing=fixed` memory commit. The card's `info.json`
  lists `memory_bytes` as 18,000,000,000.

If the route fails, look at `journalctl -u llama-swap`. Two endpoints help:
`/upstream/granite-vision-5.0-4b/v1/status` shows the registration error,
and `/upstream/granite-vision-5.0-4b/dashboard/` shows the dashboard.

Every speed figure for this model comes from loom-fun's own report, measured
against llama.cpp on the same GGUF:

- Prefill: +72 % to +85 %.
- Decode: +0 % to +8 %.

The report's tool-calling check fails. No accuracy figures were found for
the Q4_K_M quantisation.
