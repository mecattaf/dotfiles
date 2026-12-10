# Scheduled

Scheduled is work that happens later, on a cron time, without a systemd
timer per job. The dotfiles declare exactly one clock for it: the
`scheduled-heartbeat.service`/`.timer` pair (D52, hourly, OnStartupSec
2min, Persistent, `home/scheduled.nix`, on the brain host, the NAS).

The heartbeat is a nudger. Each tick:
- reads the item files at `<agency>/.agency/scheduled/<item>.jsonc` (one
  item per file; the master agency is `~`);
- decodes their cron times against the present hour;
- links one occurrence record per due item into the floor's inbox;
- starts the floor unit, `agency-floor-nudge.service` (named by
  `SCHEDULED_FLOOR_UNIT`), when records wait and the unit is stopped or
  failed. That oneshot runs `agency floor.nudge` once. With the nudge
  switched off the tick wakes nothing ([The nudge off](#the-nudge-off)).

It holds no floor logic. The floor's scheduled Source turns each record
into work, and the floor decides what runs. The heartbeat never:
- stops, restarts, reloads or masks the floor unit, or waits for it;
- talks to the Agency core (only the nudge unit does, through `agency`);
- runs a command from an item.

The floor itself stays free of clocks ("NO SCHEDULES EVER"): this
heartbeat is the one clock, and it only links records and starts one
unit. The floor is the factory-floor plugin of the Agency core, installed
into the core with `agency install_bundle` and not declared here; the
dotfiles declare only its nudge. Its scheduled Source reads the inbox on
a nudge, never on a timer of its own.

## From the seat: the first item

Run these on the NAS as the user who owns the agencies. The `scheduled`
program and the environment it needs (`SCHEDULED_INBOX` and
`SCHEDULED_FLOOR_UNIT`) come together: the
installed command carries them as defaults (a wrapper), so Claude Code, a
Herdr or hc pane and a plain shell all reach the same inbox and floor
with nothing exported. Herdr panes and Claude Code never run a login
shell, so Home Manager's session variables cannot be relied on there; the
wrapper does not need them. A variable set by hand still wins.

```sh
scheduled new master:weekly-review --cron '0 7 * * 1' --tz Europe/Paris \
  --prompt 'List the open pull requests of the repositories under ~/src and say which need me.'
scheduled show master:weekly-review -n 3   # the next three instants, in UTC
scheduled run master:weekly-review          # try it now, while it is still off
scheduled history master:weekly-review      # the floor received it (done) or refused it (bad)
scheduled set master:weekly-review enabled true   # arm it
```

1. `new` writes `~/.agency/scheduled/weekly-review.jsonc` with
   `"enabled": false`. A new item is always off.
2. `run` writes one manual record into the inbox and starts the floor
   unit if it is stopped or failed. It does not wait for the work. With
   the nudge off it says so, and the record waits in the inbox.
3. Read the result where the work went
   ([Where the results are](#where-the-results-are)).
4. When the trial run did what was meant, arm the item. The first
   hourly tick that sees it armed fires nothing; its first occurrence is
   the first due instant after that tick. Arm at least an hour before
   the first instant you want: armed at 06:30, an item due at 07:00
   first runs at its next instant after 07:00.

Another agency is any folder with a `.agency/` directory, up to three
levels below `~`. Its id is its path relative to `~`:

```sh
mkdir -p ~/work/acme/.agency/prompts        # the agency, and the prompt file, exist first
$EDITOR ~/work/acme/.agency/prompts/nightly-tests.md
scheduled new work/acme:nightly-tests --cron '0 3 * * *' --tz Europe/Paris \
  --prompt-file .agency/prompts/nightly-tests.md
```

That item runs with `~/work/acme` as its working directory. A
`prompt-file` is relative to the agency folder, must exist and stay
inside it, and is read again at every tick, so editing the prompt file
changes the next occurrence.

## An item

```jsonc
// ~/.agency/scheduled/weekly-review.jsonc
{
  "$schema": "scheduled-item.v1",
  "name": "Weekly review",                    // optional; defaults to the file stem
  "enabled": false,                           // required: false writes no record
  "on": { "schedule": [{ "cron": "0 7 * * 1", "timezone": "Europe/Paris" }] },
  "job": {
    "prompt": [                               // a string, or lines joined with \n
      "List the open pull requests of the repositories under ~/src.",
      "Say which need me, and why. Change nothing."
    ]
  }
}
```

| Key | Required | Rule |
|---|---|---|
| `enabled` | yes | `true` or `false`, no default. `false`: the tick writes no record for it and withdraws a waiting one; `scheduled run` still works |
| `on.schedule` | yes | 1–8 entries `{ "cron", "timezone" }`. Five-field cron; an IANA zone per entry. Instants closer than 60 min across all entries are an error (`density`), a cron that never fires is an error (`never`), a DST gap is a warning (`dst-gap`) |
| `job.prompt` or `job.prompt-file` | exactly one | 1 B–32 KiB of UTF-8. The text is frozen into each record when it is written |
| `name` | no | 1–80 characters, the display title |
| `$schema`, `x-*` | no | ignored, kept |

The file name is the item id: `^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$`.
The file, `scheduled/` and `.agency/` must belong to the user the heartbeat
runs as and not be group- or world-writable, because an item's work runs with full permissions.

Any condition, outcome check, hold or context goes into `job.prompt` in
words: the main Session judges it when the occurrence arrives ("skip if
the journal for that date already exists", "only on workdays"). Keys
that tried to do this are errors that name where their intent now goes:
- `if`, `window`, `outcome`, `hold`, `context`;
- `concurrency`, `permissions`;
- `on.workflow_dispatch` (use `scheduled run`);
- `job.cwd` (the agency folder is the working directory), `job.timeout`.

`model`, `profile`, `priority`, `pair`, `env` and `secrets` are refused:
scheduled work runs in one Category of the floor's compute, its scheduled
Source's `scheduledCategory` setting (default `high frontier`), and it is
ranked by its agency's place in the floor's agency index. `workflow` is
refused too; to run a workflow
script on a schedule, see [Starting a workflow from an
item](#starting-a-workflow-from-an-item).

Prefer `:00` minutes, and never 02:00–02:59 in Europe/Paris: that hour
is skipped or repeated at a DST change.

## What happens when it is due

1. **The tick.** The timer fires at every full hour. A tick missed
   while the NAS was off runs when the user manager starts again
   (`Persistent`).
2. **Latest only.** For each valid, enabled item the tick collects every
   due instant since the last tick (or since the item was armed). It
   writes one record, for the latest, and counts the rest in `missed`.
   An hourly item after a 3-hour outage gives one record with
   `missed: 2`, never three runs. A floor's Source applies the same rule
   when it reads (the occurrence-record contract): of two waiting records
   of one item, only the newest becomes work.
3. **The record.** One JSON file, occurrence record v1, is linked into
   `<stateDir>/inbox/scheduled/` as
   `<namespace>~<item>@<yyyymmddThhmmZ>.json`. It carries the agency
   folder (`cwd`), the item file, the revision and the prompt text as
   read now.
4. **The wake.** If records wait and the floor unit is stopped (or
   failed), the tick runs `systemctl --user start --no-block <unit>`.
   It queues the start job and does not wait for it. It never stops,
   restarts or reloads the unit. With the nudge off, nothing is woken
   and the record waits.
5. **The nudge.** `agency-floor-nudge.service` runs `agency floor.nudge`
   once: the floor reads its Intent folders and the scheduled inbox,
   then runs its Drain. Its scheduled Source turns each record into one
   Ticket marked scheduled, in the record's agency, and moves the file to
   `.done/` (or to `.bad/` with a `.error` beside it).
6. **The work** is the floor's: the Ticket runs in the agency folder,
   listed outside the sequence of work to completion. See the
   factory-floor plugin's own documentation.

An edit to an item takes effect at the next hourly pass, never sooner.
A record already written keeps the text it froze.

## Where the results are

The work is the report: there is no report file and no result table.

| What | Where |
|---|---|
| Did the floor get the record? | `scheduled history [ID]`: `done` or `bad` with the error |
| Is the floor unit up, and why not | `systemctl --user status <unit>`; `journalctl --user -u <unit>` |
| The decision and the work | the floor's own record: the `agency` CLI (`agency floor.status`, `agency floor.show`, once the plugin is installed) |
| A Claude worker's full session | `~/.claude-work/projects/<cwd slug>/<session>.jsonl`, the cc2 seat. The slug is the agency path with every `/` and `.` as `-`: `/home/me/work/acme` is `-home-me-work-acme` |

## Failure is passive

Nothing retries and nothing pages. Work that fails is the floor's to
show; the next due occurrence arrives as its own record. A record the
Source refused is in `.bad/` and in `scheduled history`. The heartbeat
itself exits 1 only when it cannot hand off or wake the floor, which the
user-unit tripwire surfaces ([Failure table](#failure-table)). A nudge
that fails (the Agency core down, say) leaves `agency-floor-nudge.service`
failed; the next tick that finds records waiting logs it, starts the unit
again and exits 1. With the nudge off, a waiting record is not a fault:
the tick exits 0.

## Starting a workflow from an item

A workflow is not an item and has no key in one. An item starts one the
way a person does, with `agency floor.workflow.start` written in its
prompt: the occurrence becomes a scheduled Ticket in the item's agency,
and that Ticket runs the command.

```jsonc
// ~/work/acme/.agency/scheduled/release-notes.jsonc
{
  "enabled": false,
  "on": { "schedule": [{ "cron": "0 6 * * 5", "timezone": "Europe/Paris" }] },
  "job": {
    "prompt": [
      "Run: agency floor.workflow.start /home/me/work/acme/release-notes.workflow.js --agency work/acme --scheduled",
      "Then report the workflow id and the Tickets it printed. Change nothing else."
    ]
  }
}
```

`agency floor.workflow.start <file> --agency <id> [--category NAME] [--args JSON] [--scheduled]`:

- `<file>` is the full path of a `.json` plan or a `.js` workflow. The
  verb runs in the Agency core, so a relative path is refused. Each node
  becomes a queued Ticket, and each call makes a new workflow id.
- `--agency <id>` is the agency for a file that names none (repeat it for
  several). The id is the folder's path under `~` (`work/acme`; the home
  folder is `master`), and the floor must see it in its agency index.
- `--category NAME` is the Category for the prompt nodes that name none;
  `--args JSON` is the value a `.js` workflow reads as `args`.
- `--scheduled` lists the started nodes "scheduled, outside the
  sequence", as the occurrence's own Ticket is listed.

`scheduled run work/acme:release-notes` starts it now: it writes the
record and starts the nudge.

## The pieces

| What | Where |
|---|---|
| Items | `<agency>/.agency/scheduled/<item>.jsonc`, schema v1 (`scheduled schema`) |
| Inbox, written by the heartbeat and by `scheduled run` | `<stateDir>/inbox/scheduled/*.json`, through `.tmp/` |
| Inbox, owned by the floor's Source | `.done/` (received), `.bad/` (refused, with `<name>.error`) |
| Heartbeat state (`heartbeat.json`, `intake.json`, `.tick.lock`) | `~/.local/state/scheduled` (systemd `StateDirectory`) |
| The floor unit | `agency-floor-nudge.service`, a oneshot that runs `agency floor.nudge` once (`home/scheduled.nix`), named by `SCHEDULED_FLOOR_UNIT`; `services.scheduledHeartbeat.floorNudge = false` names none |
| The skill | `scheduled`, kept outside dotfiles since 2026-12-08 ([below](#the-skill)) |

`<stateDir>` is `~/.agency/state/master`, written literally in
`home/scheduled.nix`; it is the floor's scheduled Source's default
`inbox`. `home/scheduled.nix` passes `SCHEDULED_INBOX` and
`SCHEDULED_FLOOR_UNIT` to the service. The installed
`scheduled` command carries the same values as defaults (a wrapper),
because Home Manager's session variables reach no NAS shell, Herdr or
Claude Code. A variable set by hand still wins. `tests/scheduled` asserts
the inbox path, the floor variable and the nudge unit, and evaluates the
nudge off; `checks.scheduled-vm` runs `scheduled run` with no environment.

## A tick

1. Lock, then guard: a state written by another machine or a newer
   version is refused.
2. Intake: stat every item and re-parse what changed. A file younger
   than 2 s keeps its previous parse.
3. Decode: due instants in `(max(lastTick, armedSince), now]`. Only the
   latest is due, and `missed` counts the others. An item first seen in
   this pass has nothing due; neither does a first tick or a clock that
   went back.
4. Hand off: write `.tmp/<name>.<pid>.<hex>` (mode 0600, fsync), then
   `link()` it to the inbox. An existing record or `.done/<name>`
   answers `exists`.
5. Withdraw: while the floor is not running, starting or stopping, the
   tick unlinks its own waiting records of items that are no longer valid
   and enabled.
6. Wake, only when records wait and a floor unit is named. One
   `systemctl --user show --property=LoadState,ActiveState,SubState,Result,ExecMainStatus -- <unit>`
   reads it once per tick, before step 5's withdrawal (a live floor
   blocks the withdrawal), and the table decides:

   | `systemctl show` says | State in the line | What the tick does | Exit |
   |---|---|---|---|
   | ActiveState `active`, `reloading`, `refreshing` | running | nothing | 0 |
   | ActiveState `activating` (also `auto-restart`) | starting | nothing | 0 |
   | ActiveState `deactivating` | stopping | nothing | 0 |
   | ActiveState `inactive` | stopped | `systemctl --user start --no-block -- <unit>` | 0, or 1 if systemctl refuses the job |
   | ActiveState `failed` | failed | the same start | 1 |
   | LoadState `masked` | masked | nothing | 0 |
   | LoadState `not-found` | not-found | nothing | 1 |
   | LoadState `bad-setting`, `error`; another ActiveState | that word | nothing | 1 |
   | systemctl fails, or the name is not a full unit name | unavailable | nothing | 1 |

   A unit in motion (active, activating, deactivating) is live whatever
   its LoadState, so a unit whose file vanished while it runs is left
   alone. `--no-block`
   returns once the job is queued: `result=queued` says the start was
   asked for, not that the floor came up. A unit whose `Condition…=`
   fails, or that dies at once, shows at the next tick as stopped or
   failed. `enabled: false` items write no records, so nothing wakes the
   floor until Tom enables an item or runs one by hand.

   The unit name must be a full unit name with a `.service` or `.target`
   suffix (`agency-floor-nudge.service`); a glob, a path or a name starting
   with `-` is refused before systemctl runs (`error=invalid-unit-name`),
   because `systemctl start` expands globs and turns a path into a mount
   unit.

## The nudge off

`services.scheduledHeartbeat.floorNudge` (`home/scheduled.nix`, default
`true`) is the one switch for the wake. Set it `false` and switch: the
heartbeat names no floor unit, the service and the installed command
carry no `SCHEDULED_FLOOR_UNIT`, and `agency-floor-nudge.service` is not
declared. `tests/scheduled` evaluates this mode.

- A due tick links its record into the inbox, logs no `floor` line,
  runs no systemctl and exits 0. The record waits.
- The withdrawal still runs (no floor is reading), so a record of an
  item disabled or removed meanwhile is withdrawn at the next tick.
- `scheduled run ID` writes its record, prints `floor: none`, and says on
  stderr that no floor was woken and the record waits in the inbox.
- Waiting records accumulate, one per item per due instant, until a
  floor reads the inbox.

To have the floor read the inbox once without changing the host, run
`agency floor.nudge` by hand.

Record names are `<namespace>~<item>@<yyyymmddThhmmZ>.json` for a
schedule and `<namespace>~<item>@run~<ULID>.json` for a manual run. A `/`
in the namespace is written `+`. The record format (v1) is the fork's;
`pkgs/scheduled/test/fixtures/occurrence-v1.json` is byte-identical to
the fork's `tests/fixtures/scheduled-occurrence-v1.json`.

## Commissioning order

The order matters; each step assumes the previous one landed. Rollback at
any step is the previous NixOS generation; [Rollback](#rollback) says what
that generation still runs.

1. Branch, gates, merge:
   - `nix eval` on the NAS;
   - the `scheduled` and `scheduled-vm` checks on strix-coordinator,
     after `df -h /nix`;
   - the NAS toplevel build;
   - `switch-to-configuration dry-activate` on the NAS.
2. Switch the NAS, attended. After the switch the timer runs, but
   `ConditionPathIsDirectory` skips every tick until `~/.agency` exists.
   On a host where `~/.agency` and enabled items already exist (as on the
   NAS), the switch is not inert: the first hourly tick after it finds
   the records waiting in the inbox and starts
   `agency-floor-nudge.service` once. The floor then takes the newest
   record of each item and moves the older ones to `.done/` unrun.
   Before switching, check what waits:

   ```sh
   ls ~/.agency/state/master/inbox/scheduled
   ```
3. Install the floor plugin into the Agency core (outside dotfiles) and
   run `agency floor.nudge` once by hand. Its scheduled Source reads
   `<stateDir>/inbox/scheduled` unless its `inbox` setting names another.
4. Place the master items, every one with `"enabled": false`. Each is
   `~/.agency/scheduled/<item>.jsonc`, item v1 (`scheduled schema`); an
   item written for an earlier layout is not v1, so rewrite a copy of it
   and leave the original where it is. Write the files by hand, or start
   each with `scheduled new`, which creates the directory and always
   writes `"enabled": false` (a `--prompt-file` must exist first; or
   pass `--prompt TEXT`):

   ```sh
   mkdir -p ~/.agency/scheduled
   scheduled new master:<item> --cron '0 6 * * *' --tz <zone> --prompt-file .agency/prompts/<item>.md
   scheduled validate --all      # exit 0: every item is valid
   scheduled ls                  # every item listed disabled, none invalid
   ```
5. First tick by hand, then read the journal:

   ```sh
   systemctl --user start scheduled-heartbeat.service
   journalctl --user -u scheduled-heartbeat -n 20 -o cat
   ```

   Expect a `pass` line, no `<3>` line, and `heartbeat.json` written.
6. `scheduled run master:<item>` once. One record appears in the inbox,
   `agency-floor-nudge.service` starts, and the record moves to
   `.done/`. `scheduled history` lists it.
7. Tom enables an item. Only Tom does this.

## Everyday commands

`ID` is `<agency id>:<item>`; a bare item resolves when exactly one
agency has it.

```sh
scheduled ls [--agency A]            # one row per item: enabled/disabled/invalid, next instant
scheduled show ID [-n N]             # the parsed item, next instants, last records from .done/ and .bad/
scheduled validate --all             # or explicit PATHs, or --stdin --as PATH
scheduled schema                     # the JSON Schema of item v1
scheduled new ID --cron '0 6 * * *' --tz Europe/Paris --prompt TEXT   # always enabled: false
scheduled set ID enabled true        # arm (false to disarm); --expect REV to guard
scheduled set ID on.schedule[0].cron '"0 6 * * 1"'
scheduled set ID name --unset
scheduled rm ID [--expect REV]
scheduled run ID [--json]            # one manual record now, then the wake table
scheduled history [ID] [-n N]        # what the Source received (done) or refused (bad)
```

Writes validate first and refuse invalid text. `set` keeps the file's
comments. A `VALUE` is read as JSON when it parses, else as a string, so
a cron needs its quotes inside the shell quotes. `--expect` compares with
the current revision (the 12 hex `ls` and `show` print). A conflict exits
3 and nothing is written.

`run` works on a disabled item: `enabled: false` cancels only scheduled
occurrences. It does not wait for the work. The floor's own record (its
scheduled Ticket, `agency floor.ls`) is where the work is followed.

`run` and `history` take the inbox from `SCHEDULED_INBOX`, and `run` takes
the floor unit from `SCHEDULED_FLOOR_UNIT`. The installed command defaults
them; set them, or pass `--inbox DIR --floor-unit NAME` to `run`, to
override. Without an inbox, `run` exits 2 and names both ways to give one.
Without a floor unit (unset, or `SCHEDULED_FLOOR_UNIT=` set empty), it
writes the record, prints `floor: none` and says on stderr that it woke no
floor; the record waits in the inbox.

Exit codes: 0 ok, 1 refused or a fault, 2 usage, 3 revision conflict.

## The skill

Claude Code on either seat knows these rules through the `scheduled`
skill. Skills left dotfiles on 2026-12-08 and are managed outside it, so
this repository no longer holds the skill or links it into
`~/.claude/skills` or `~/.claude-work/skills`. The `scheduled` command, its
units and this document stay here.

## Journal queries

```sh
journalctl --user -u scheduled-heartbeat -n 20 -o cat
journalctl --user -u agency-floor-nudge       # the nudge: what agency floor.nudge printed
```

Lines carry an sd-daemon priority prefix, which journald strips into
`PRIORITY`. The vocabulary is `pass`, `decode`, `withdrawn`, `invalid`,
`floor`, `guard` and `new-agency`. `reason=timer` means systemd fired the
tick; `reason=manual` means it ran any other way. A healthy tick:

```
<6>decode item=master:weekly-review due=2026-11-16T06:00:00.000Z result=created
<5>floor action=start unit=agency-floor-nudge.service state=stopped waiting=1 result=queued
<6>pass reason=timer took_ms=412 discover_ms=48 agencies=1 items=3 waiting=1
```

With the nudge off, the same tick has no `floor` line.

## Failure table

| Symptom | What it means | What to do |
|---|---|---|
| `<4>invalid item=... rev=... at=l:c` | An item fails validation and is skipped. It is logged once per revision. | Fix the file, then `scheduled validate --all` |
| `<4>invalid item=... reason=ownership\|file` | An item fails before its bytes are read: not ours, group- or world-writable, not a regular file, over 64 KiB or unreadable. Logged once per error and stat tuple. | `chmod 600` or fix the file; the next tick reads it again |
| `<4>invalid path=... reason=stem\|agency-name\|ownership` | Discovery skipped a file or folder: a stem that is not `[a-z0-9-]`, `~/master/.agency`, or a writable `.agency/`. Logged once. | Rename or fix it |
| `<4>discover unreadable path=... error=...` | A `scheduled/` folder, or a folder above known items, cannot be read. Its items keep their last parse and their waiting records are kept; the tick exits 1. | Restore the folder's permissions or mount |
| `<5>withdrawn occurrence=... reason=disabled\|removed\|invalid` | A waiting record of an item that is no longer valid and enabled was withdrawn | Intended |
| `<4>floor masked waiting=N` | The floor unit is masked; records wait | Unmask deliberately, or accept that the floor is off |
| `<3>floor action=start unit=U state=failed child=...` | The floor unit failed: `child=exit:N` or `signal:N` from its main process, else `result:R`, systemd's Result. The tick queued a start and exits 1 anyway, so the failure is seen. | `journalctl --user -u U`, fix, check the next tick |
| `<3>floor action=start unit=U ... result=failed error=...` | systemctl refused the start job | The error says why; `systemctl --user status U` |
| `<5>floor action=start ... result=queued`, yet the floor is down | The start was only queued (`--no-block`); the unit's condition failed or it died at once | `systemctl --user status U`; the next tick reads it again |
| `<3>floor state=not-found waiting=N` | systemd knows no unit of that name and records wait | Declare the unit, or fix `SCHEDULED_FLOOR_UNIT` |
| `<3>floor state=bad-setting\|error remedy=...` | systemd could not load the unit file | Follow the remedy (`systemctl --user status U`) |
| `<3>floor state=unavailable error=...` | systemctl could not be asked (no user bus), or `error=invalid-unit-name`: the name lacks its suffix or is a glob or path | Check the user manager; name the unit in full |
| `<3>guard machine-id differs: state from another host` | `~/.local/state/scheduled` came from a different machine | Restore the local state; never share it between hosts |
| `<4>clock went back` | The clock is behind `lastTick` | Nothing is handed off; `lastTick` is kept |
| `scheduled tick: --now needs an explicit --state-dir` | A `--now` pass would commit its `lastTick` into the heartbeat's own state | Pass a scratch `--state-dir` |
| records stay in the inbox | No floor reads them: the nudge is off ([The nudge off](#the-nudge-off)), the nudge fails, or the floor's Source is off | `scheduled history`; `journalctl --user -u agency-floor-nudge`; `agency floor.status`; the Source moves each record to `.done/` or `.bad/` |
| `.bad/<name>.error` | The Source refused a record | `scheduled history ID` shows the error |
| `done` in history, but no work | A newer record of the item superseded it (latest only), or its Ticket waits on the floor | `agency floor.ls` |

The user-unit tripwire sees the heartbeat's exit 1 as a failed start job,
so a refused tick surfaces. The tick never runs `reset-failed`.

## Rollback

Any step back is the previous NixOS generation, and it does not leave
`~/.agency` alone. A generation from before scheduled 0.2.0 runs heartbeat
0.1.0, which reads `.agency/workflows/` and keeps its state under
`~/.agency/state/master`; items under `.agency/scheduled/` are ignored
until you roll forward.

A generation from before `agency-floor-nudge.service` names no floor
unit: its tick links records and wakes nothing.

To quiet things without a generation switch, use one of these:
- `scheduled set ID enabled false` for an item;
- stop the timer through Home Manager;
- turn the nudge off ([The nudge off](#the-nudge-off)) and switch.

Do not mask `agency-floor-nudge.service`: its file is a Home Manager link
in `~/.config/systemd/user`, so a plain mask refuses to replace it and a
forced one fights the next activation. A oneshot has nothing to stop: a
tick that finds records waiting starts it again.

Waiting records of a disabled item are withdrawn at the next tick while
the floor is stopped.

## State at install

Nix installs no item. `scheduled new` always writes `"enabled": false`,
and an item placed by hand starts the same way. On a host with no enabled
item and an empty inbox, the heartbeat ticks, writes no record and starts
nothing, so nothing runs unattended before an item is enabled. A host
where `~/.agency` and enabled items already exist (as on the NAS) is not
in that state: the first hourly tick after the switch finds the records
waiting and starts `agency-floor-nudge.service` once, so the floor takes
the newest record of each item and moves the older ones to `.done/`
unrun. Check what waits with `ls ~/.agency/state/master/inbox/scheduled`
before switching. The items in `pkgs/scheduled/test/fixtures/master/` are
synthetic examples for the tests, not copies of real ones: real items
live only in their agency's `.agency/scheduled/`.
