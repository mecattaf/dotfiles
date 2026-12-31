# Scheduled work

The hourly heartbeat on NAS is the only cron job. It reads every `<agency>/.agency/scheduled/<item>.jsonc` (the master agency is `~`), and subfolders such as `proposed/` are not read. No enabled item means nothing to do; the heartbeat itself stays on. `scheduled schema` prints the item format.

## A tick

- A due `job.run` item is a command and its arguments, no shell. It runs in the agency folder as the user unit `scheduled-run-<agency>-<item>.service`, with `SCHEDULED_DUE` set and a limit of `timeout-minutes` (default 60). Items run one after another, once for the latest missed time. A failed command is a failed unit; the tick itself still succeeds. A run cut off by a power loss is not repeated.
- A due `job.prompt` item becomes a record in the floor's inbox and the tick nudges the floor. A record means delivery, not a result: check `scheduled history ID` and `agency floor.ls`.

## Everyday commands

1. Look: `scheduled ls`, `scheduled show ID` (last result and its age), `journalctl --user -u scheduled-run-master-ITEM`.
2. Arm a proposed item. Move it: `mv ~/.agency/scheduled/proposed/ITEM.jsonc ~/.agency/scheduled/`. Check it: `scheduled validate --all`, where a warning names a missing program (before the move it looks in the wrong folder). Run it once while watching: `scheduled run master:ITEM`. This does the real work, even while disabled. Then `scheduled set master:ITEM enabled true --expect REV`, with REV from `scheduled ls`.
3. Disarm: `scheduled set master:ITEM enabled false`. To stop a run: `systemctl --user stop scheduled-run-master-ITEM`.

## Starting a workflow from an item

Put `agency floor.workflow.start <file> --agency <id> --scheduled` in `job.prompt`. There is no `workflow` key.
The core and its plugins are in [home/agency.nix](../home/agency.nix). Before retiring [seats](../home/dot_local/bin/seats), check that the Usage plugin supplies complete `seat-capacity/1` rows to the floor and to [fleet status](../modules/fleet-status.nix).
