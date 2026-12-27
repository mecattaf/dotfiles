# Choose a task

Read the matching row. Open the linked code for exact options and check names. For deployment, also read [fleet](fleet.md).

| Task | Start here |
|---|---|
| Change a pin, kernel, host or generation | [Build, stage and verify](fleet.md) |
| Restore connectivity or onboard hardware | [Transport](nas-agent-transport.md) · [Dormant worker](strix-worker-install.md) |
| Change disks, mounts or backups | [NAS storage](nas/system-off-emmc.md) |
| Debug a terminal, SSH attachment or editor | [Herdr and Kitty](herdr-core.md) |
| Use AirPods or dictate on the Zenbook | [AirPods and dictation](client-airpods.md) |
| Change the Zenbook shell, input, appearance or audio | [Domicile and Imagine](client-domicile.md) · [Fonts](fonts/README.md) |
| Run a model on the Zenbook's Intel NPU | [Toolchain and check](client-npu.md) |
| Configure accounts, plugins, credentials or billing | [Provider access](free-lanes.md) · [Capacity check](local-ai/claude-capacity.md) |
| Manage Agency plugins or scheduled work | [Heartbeat and floor](scheduled.md) |
| Inspect the gallery, serve a model or change weights | [Gufo and routing](gufo-demand.md) · [Model storage](nas/model-archive.md) |
| Handle recordings, speech or handwriting | [Speech and calls](speech-operations.md) · [Handwriting](handwriting-intake.md) |
| Prepare or recover the external PS4 system | [Attended installation](ps4-dummy-install.md) |
| Check a PS4 boot or request clean shutdown from the NAS | [Remote operation](ps4-remote.md) |

See [manual tests](../tests/README.md) for checks that need runtime isolation, hardware or a VM.

## Historical evidence

For an old incident, measurement, receipt or procedure, use `git show 2bbdefe4dcedd80ec36b298144d45bfe16af4f4c:docs/<path>`. Browse the [frozen tree](https://github.com/mecattaf/dotfiles/tree/2bbdefe4dcedd80ec36b298144d45bfe16af4f4c/docs) or search it with `git grep -in -e 'term' 2bbdefe4dcedd80ec36b298144d45bfe16af4f4c -- docs`. Check the current module before reusing a command. The earlier archive is at `74d76a53:docs/old`.

Find earlier decisions in context with `git grep -inw Tom 62c88133 -- '*.nix'`.
