# Fleet integration (dotfiles side)

Status: prepared and evaluated, NOT switched on. No host enables it, and no
service was switched, restarted or reconfigured while preparing it.

## What the module does

`modules/reax-decision.nix` adds `services.reax-decision`. When enabled on a
host that runs llama-swap, it registers one route (`reax14`, ttl 600 s,
`/ready` check) whose command is

    gufo serve --host 127.0.0.1 --port $PORT decision \
      --model /var/lib/local-models/reax-1.4/reax14-native-reference.json \
      --served-model-name reax14

with `GUFO_EXTENSIONS_DIR` pointing at the extension store. All three members
load when the process starts and stay resident; the llama-swap ttl unloads them
by process exit, like every other model. The route changes no platform profile
and no power setting, and it leaves the llama-swap unit untouched apart from its
generated config file.

Options: `enable` (default false), `package` (gufo 0.41 `release`),
`extensionsDir`, `modelRoot`, `profile`, `servedModelName`, `idleSeconds`,
`extraArgs`. There is no context option: the 32,768-token Gemma admission limit
is built into the extension, and a request over live memory is refused whole.

## How to enable it later

1. Install reax 0.1.0 into the extension store: `gufo extension install <repo or
   checkout>` with `GUFO_EXTENSIONS_DIR=/var/lib/gufo-extensions` (readable by the
   llama-swap service).
2. Place the pinned decisionmodels/REAX-1.4 release (about 135 GB) at
   `/var/lib/local-models/reax-1.4`, plus the native profile.
3. Set `services.reax-decision.enable = true;` in `hosts/strix-coordinator`
   and switch. This is Tom's decision; nothing here does it.

The model root is a plain path, not a `lib/local-models.nix` catalog entry, so
the loan and its sha checks are not wired in yet. Adding the catalog entry is the
follow-up if Tom wants the same bundle guard as the other routes.

## Memory

About 80.5 GiB resident when idle and about 92.4 GiB at the peak (32,768 Gemma
tokens). With the 128 GB host this leaves little room, so the route is
swapped with every other model by llama-swap (one backend at a time) and must not
be run beside another GPU service.

## Tests

`tests/reax-demand` (flake check `reax-demand`) asserts by evaluation that the
route is absent on every host, that enabling it renders the expected command,
ttl and endpoint, that no power or platform-profile text appears, and that the
llama-swap unit keeps its settings. The launcher is shellchecked.
