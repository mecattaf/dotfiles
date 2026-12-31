# Inspect local inference

```sh
nix eval --json .#lib.modelGallery
```

`artifacts` maps each pinned ID to its kind, logical bytes and whether the coordinator selects it. `routes` lists configured llama-swap IDs. A draft, voice or tokenizer can support another model. A selected checkpoint can have no endpoint. For file hashes and provenance evaluate `.#lib.localModelCatalog.artifacts`. No model is downloaded by evaluation.

For live state, read [the endpoint](../lib/local-model.nix) and query `/health`, `/v1/models` and `/running`. The last two distinguish advertised routes from loaded processes. An empty running list can be healthy. Avoid inference requests, `/upstream/` probes or reloads during inspection. Compare the running generation with the checkout before diagnosing a mismatch.

## Change a route

Keep one NixOS-managed llama-swap on the coordinator and Gufo children on loopback. Use the latest stable Gufo with compatible pinned extensions. Inspect [host selections](../hosts/strix-coordinator/default.nix), [shared defaults](../modules/strix.nix), [service wiring](../modules/gufo.nix), [options](../modules/gufo-options.nix), [direct units](../modules/gufo-units.nix), [demand rendering](../modules/gufo-models.nix) and [call providers](../modules/gufo-nemotron-speech.nix). Preserve the single-backend policy, timeouts, LAN boundary and served IDs. Check `gufo-demand`, `gufo-unit-policy` and `fleet-connectivity`.

Keep [weight transactions](nas/model-archive.md) separate. Registration upstream does not add a route. Qualify new memory budgets and actual GPU behavior in an idle window. Never infer co-residency from file sizes. `nix build .#multi-gufo` provides [multi-gufo](https://github.com/rullopat/multi-gufo)'s `measure` and `gen` for proposing pool values. Apply only reviewed values in `services.llama-swap.settings`. Skip its `pull`, host setup and `service -install`, which would add a second supervisor.
