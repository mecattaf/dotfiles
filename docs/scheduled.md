# Scheduled work

Run `scheduled schema` on NAS for the installed item format. Inspect [the schema](../pkgs/scheduled/src/lib/schema.mjs), [tick](../pkgs/scheduled/src/lib/tick.mjs) and [units](../home/scheduled.nix) for behavior. Keep skills outside dotfiles.

## Agency

Nix supplies [the NAS core and supervisor](../home/agency.nix). Use `agency list_bundles` and `agency tree` for the running profile. Install plugins with `agency install_bundle` from a checkout or pinned repository. Keep plugin settings and updates outside Nix. The hourly timer hands off due records through `floor.nudge`. A changed core stays running until an attended restart when idle, so the profile CLI can be newer than the running core.
Factory Floor and [fleet status](../modules/fleet-status.nix) both read `seats --json --no-spend`. Before retiring [seats](../home/dot_local/bin/seats), verify that the Usage plugin supplies complete `seat-capacity/1` rows for both consumers. Missing rows can look like spare capacity.

## Everyday commands

1. Inspect `scheduled ls` and `scheduled show ID`. Use `<agency>:<item>` when names overlap. Jobs live under `<agency>/.agency/scheduled/<item>.jsonc`. The master agency is `~`.
2. Use `scheduled new` to create a disabled item. Edit with `scheduled set` and guard concurrent edits with `--expect REV`. On conflict, re-read. Run `scheduled validate --all` and inspect the next instants and timezone before enabling. Keep files owner-controlled.
3. Diagnose with `scheduled history ID`, heartbeat logs and `agency floor.ls`. A record means delivery to the floor. Check its ticket for the result. `scheduled run ID` submits real work even when disabled.

## Starting a workflow from an item

Put `agency floor.workflow.start <file> --agency <id> --scheduled` in `job.prompt`. The item schema has no `workflow` key.

## A tick

The hourly heartbeat publishes due occurrences and nudges the floor if needed. Keep the floor clock-free. Preserve the separation between delivery and execution. Inspect rejected records before retrying. Do not restart the floor to force pickup. Run the `scheduled` check for changes.
