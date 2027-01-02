# Inspect local inference

```sh
nix eval --json .#lib.modelGallery
```

`artifacts` maps each pinned ID to its name, maker, task, kind, logical bytes, route and whether the coordinator selects it. `route` is the API model ID its line in `models.nix` gives it, or null when no route serves it. `routes` lists the llama-swap IDs configured now. A draft, voice or tokenizer can support another model. A selected checkpoint can have no endpoint. For file hashes and provenance evaluate `.#lib.localModelCatalog.artifacts`. No model is downloaded by evaluation.

For live state, read [the endpoint](../lib/local-model.nix) and query `/health`, `/v1/models` and `/running`. The last two distinguish advertised routes from loaded processes. An empty running list can be healthy. Avoid inference requests, `/upstream/` probes or reloads during inspection. Compare the running generation with the checkout before diagnosing a mismatch.

## Choose the models

[`hosts/strix-coordinator/models.nix`](../hosts/strix-coordinator/models.nix) lists every model with its size, one commented line each. Uncomment a line and deploy: that is its route and its place in the wanted set. The Strix cannot reach Hugging Face, so weights are downloaded on the NAS with `library-fetch`. Then copy them over:

```sh
ssh strix-coordinator sudo local-models-borrow --dry-run   # plan and free space
ssh strix-coordinator sudo local-models-borrow --yes       # copy and verify
```

Commenting a line out removes the route, not the files; `local-models-prune` (same two steps) deletes them. A route whose weights are missing fails to start, and the llama-swap journal names the missing file. With no model selected llama-swap still runs and advertises an empty list.

## Change a route

Keep one NixOS-managed llama-swap on the coordinator and Gufo children on loopback. Use the latest stable Gufo with compatible pinned extensions. Inspect [host selections](../hosts/strix-coordinator/models.nix), [how each is served](../hosts/strix-coordinator/gufo-models.nix), [shared defaults](../modules/strix.nix), [service wiring](../modules/gufo.nix), [options](../modules/gufo-options.nix), [direct units](../modules/gufo-units.nix), [demand rendering](../modules/gufo-models.nix) and [call providers](../modules/gufo-nemotron-speech.nix). Preserve the single-backend policy, timeouts, LAN boundary and served IDs. Check `gufo-demand`, `gufo-unit-policy` and `fleet-connectivity`.

Keep [weight transactions](nas/model-archive.md) separate. Registration upstream does not add a route. Qualify new memory budgets and actual GPU behavior in an idle window. Never infer co-residency from file sizes. `nix build .#multi-gufo` provides [multi-gufo](https://github.com/rullopat/multi-gufo)'s `measure` and `gen` for proposing pool values. Apply only reviewed values in `services.llama-swap.settings`. Skip its `pull`, host setup and `service -install`, which would add a second supervisor.
