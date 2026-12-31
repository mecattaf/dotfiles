#!/usr/bin/env node
// cli.mjs — the `scheduled` command-line entry point.
//
// Every verb is loaded lazily, so a `scheduled run` loads only its own module.
// A module that fails to load (a packaging fault) is an unhandled error, exit 1.

import { makeContext } from './lib/context.mjs';

const VERSION = '0.4.0';

// ---------------------------------------------------------------------------
// Usage text (docs/scheduled.md, Everyday commands)
// ---------------------------------------------------------------------------

const USAGE = `\
scheduled ${VERSION}

Scheduled items are <agency>/.agency/scheduled/<item>.jsonc. The heartbeat tick
starts a due "run" item as a systemd user unit, scheduled-run-<agency>-<item>.
A due "prompt" item becomes one occurrence record in the floor's inbox, and the
tick starts the floor's unit when records wait; the floor decides what happens.

USAGE:
  scheduled ls [--agency A] [--json]
  scheduled show (ID | PATH) [-n N] [--from ISO] [--inbox DIR] [--json]
  scheduled validate PATH... | --all | --stdin --as PATH  [--json]
  scheduled schema
  scheduled new ID --cron EXPR --tz ZONE (--prompt TEXT | --prompt-file PATH) [--name N]
  scheduled set ID PATH (VALUE | --unset) [--expect REV]
  scheduled rm ID [--expect REV]
  scheduled run ID [--home DIR] [--inbox DIR] [--floor-unit NAME] [--json]
  scheduled history [ID] [--inbox DIR] [-n N] [--json]
  scheduled tick --inbox DIR [--state-dir DIR] [--home DIR] [--floor-unit NAME]
                 [--now ISO --state-dir DIR] [--json]

ENVIRONMENT:
  SCHEDULED_INBOX       default --inbox (the floor's inbox, <stateDir>/inbox/scheduled)
  SCHEDULED_FLOOR_UNIT  default --floor-unit: the floor's systemd user unit, with its
                        suffix (agency-floor-nudge.service); unset or empty wakes nothing
  SCHEDULED_STATE_DIR   default --state-dir, then STATE_DIRECTORY, then
                        $XDG_STATE_HOME/scheduled
  SCHEDULED_SYSTEMCTL   systemctl binary (default /run/current-system/sw/bin/systemctl)
  SCHEDULED_SYSTEMD_RUN systemd-run binary (default /run/current-system/sw/bin/systemd-run)
  SCHEDULED_RUN_PATH    PATH of a "run" command; unset or empty: the user manager's

EXIT CODES:
  0  done
  1  refused (invalid, not found) or a fault the journal names
     (scheduled run ID of a "run" item: the command's own exit code)
  2  usage error
  3  conflict (--expect mismatch)
`;

// ---------------------------------------------------------------------------
// Verb → module mapping
// ---------------------------------------------------------------------------

const VERB_MODULES = {
  ls:       './verbs/ls.mjs',
  show:     './verbs/show.mjs',
  validate: './verbs/validate.mjs',
  schema:   './verbs/schema.mjs',
  new:      './verbs/new.mjs',
  set:      './verbs/set.mjs',
  rm:       './verbs/rm.mjs',
  run:      './verbs/run.mjs',
  history:  './verbs/history.mjs',
  tick:     './verbs/tick.mjs',
};

// ---------------------------------------------------------------------------
// Main
// ---------------------------------------------------------------------------

async function main() {
  const argv = process.argv.slice(2);

  // Global flags that do not require a verb.
  if (argv[0] === '--version' || argv[0] === '-V') {
    process.stdout.write(`scheduled ${VERSION}\n`);
    process.exit(0);
  }

  if (argv[0] === '--help' || argv[0] === '-h') {
    process.stdout.write(USAGE);
    process.exit(0);
  }

  // Extract verb.
  const verb = argv[0];

  if (!verb || !(verb in VERB_MODULES)) {
    if (verb) {
      process.stderr.write(`scheduled: unknown verb '${verb}'\n`);
    }
    process.stderr.write(USAGE);
    process.exit(2);
  }

  // Build context.
  const { ctx } = makeContext(argv);

  // Load verb module lazily.
  const args = argv.slice(1);
  const mod = await import(VERB_MODULES[verb]);
  const code = await mod.main(args, ctx);
  process.exit(typeof code === 'number' ? code : 0);
}

main().catch((err) => {
  // The tick's journal lines carry a syslog priority (docs/scheduled.md, Journal queries; C3.12 in test/tick.test.mjs); so does its crash.
  const prefix = process.argv[2] === 'tick' ? '<3>' : '';
  process.stderr.write(`${prefix}scheduled: unhandled error: ${err.message}\n`);
  process.exit(1);
});
