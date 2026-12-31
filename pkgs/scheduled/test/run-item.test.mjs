// run-item.test.mjs — `run` items: what the tick starts, what it records, and the verbs that show it.
// systemd itself is tested in tests/scheduled-vm.

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { join } from 'node:path';
import { main as tickMain } from '../src/verbs/tick.mjs';
import { main as runMain } from '../src/verbs/run.mjs';
import { main as lsMain } from '../src/verbs/ls.mjs';
import { main as showMain } from '../src/verbs/show.mjs';
import { runUnit } from '../src/lib/run.mjs';
import { parseItem } from '../src/lib/schema.mjs';
import { validateFile } from '../src/lib/validate.mjs';
import { setupEnv, hourly, MACHINE_ID } from './helpers.mjs';

const job = (extra = {}) => hourly({ job: { run: ['tool', '--flag', '$HOME a'] }, ...extra });
const HB = 'scheduled-run-master-hb.service';

/** One tick at `iso` through the verb, as the unit runs it. */
async function tickAt(env, iso) {
  env.out.length = 0;
  const code = await tickMain([], { ...env.ctx, now: () => new Date(iso) });
  return { code, lines: env.out.join('').trim().split('\n') };
}
/** A first tick at 11:00, then the due tick shortly after 12:00. */
async function dueTick(env) {
  await tickAt(env, '2026-11-12T11:00:00.000Z');
  return tickAt(env, '2026-11-12T12:00:10.000Z');
}
const runLine = (res) => res.lines.find((l) => l.includes('run item='));
const errorsOf = (j) => parseItem(JSON.stringify(hourly({ job: j }))).problems.map((p) => p.message);

test('a due run item starts exactly one unit: its argv, working directory, time limit, PATH and due instant', async () => {
  const env = setupEnv();
  try {
    env.item('hb', job());
    const res = await dueTick(env);
    assert.equal(res.code, 0, res.lines.join('\n'));
    const calls = env.systemdRunCalls();
    assert.equal(calls.length, 1);
    assert.deepEqual(calls[0].argv, ['--user', '--wait', '--quiet', '--expand-environment=no', `--unit=${HB}`,
      '-p', `WorkingDirectory=${env.home}`, '-p', 'RuntimeMaxSec=60min', '-E', `PATH=${env.ctx.runPath}`,
      '-E', 'SCHEDULED_DUE=2026-11-12T12:00:00.000Z', '--', 'tool', '--flag', '$HOME a']);
    assert.equal(calls[0].path, env.ctx.runPath, 'systemd-run finds a bare program name on the same PATH');
    assert.deepEqual(env.systemctlCalls(), [['--user', 'reset-failed', HB]]);
    assert.match(runLine(res), new RegExp(`^<6>run item=master:hb unit=${HB} result=ok took_s=\\d+$`));
    assert.deepEqual(env.records(), [], 'nothing goes to the floor');
    const rec = env.lastRun('master~hb');
    assert.equal(rec.result, 'ok');
    assert.equal(rec.due, '2026-11-12T12:00:00.000Z');
    assert.equal(rec.by, 'scheduled-heartbeat');
    // The state was committed before the run, so the same hour never runs twice.
    await tickAt(env, '2026-11-12T12:10:00.000Z');
    assert.equal(env.systemdRunCalls().length, 1);
  } finally {
    env.cleanup();
  }
});

test('a gap of three hours runs the item once; several items run in order of due instant, then id', async () => {
  const env = setupEnv();
  try {
    env.item('b-late', job());
    env.item('a-late', job());
    env.item('c-early', job({ on: { schedule: [{ cron: '30 13 * * *', timezone: 'UTC' }] } }));
    await tickAt(env, '2026-11-12T11:00:00.000Z');
    await tickAt(env, '2026-11-12T14:00:10.000Z');
    const units = env.systemdRunCalls().map((c) => c.argv.find((a) => a.startsWith('--unit=')));
    assert.deepEqual(units, ['c-early', 'a-late', 'b-late'].map((s) => `--unit=scheduled-run-master-${s}.service`));
  } finally {
    env.cleanup();
  }
});

test('a disabled run item starts nothing', async () => {
  const env = setupEnv();
  try {
    env.item('hb', job({ enabled: false }));
    const res = await dueTick(env);
    assert.equal(res.code, 0);
    assert.deepEqual(env.systemdRunCalls(), []);
    assert.deepEqual(env.systemctlCalls(), []);
  } finally {
    env.cleanup();
  }
});

test('exit 3 gives result=failed, a record, and tick exit 0: the failed unit is the alarm', async () => {
  const env = setupEnv({ stubState: { LoadState: 'loaded', ActiveState: 'failed', SubState: 'failed', Result: 'exit-code', ExecMainStatus: '3' } });
  try {
    env.item('hb', job());
    env.stubRun({ code: 3 });
    const res = await dueTick(env);
    assert.equal(res.code, 0, res.lines.join('\n'));
    assert.match(runLine(res), /^<3>run item=master:hb .* result=failed exit=3 took_s=\d+$/);
    assert.equal(env.lastRun('master~hb').result, 'failed');
    assert.equal(env.lastRun('master~hb').exit, 3);
    // A time limit is named: systemd-run itself only answers 1.
    env.stubRun({ code: 1 });
    env.setStub({ state: 'timed-out' });
    assert.match(runLine(await tickAt(env, '2026-11-12T13:00:10.000Z')), /result=failed exit=1 reason="result:timeout"/);
  } finally {
    env.cleanup();
  }
});

test('a unit that already runs gives skipped-running and tick exit 0', async () => {
  const env = setupEnv();
  try {
    env.item('hb', job());
    env.stubRun({ code: 1, stderr: `Failed to start transient service unit: Unit ${HB} was already loaded or has a fragment file.` });
    const res = await dueTick(env);
    assert.equal(res.code, 0);
    assert.match(runLine(res), /^<4>run .* result=skipped-running /);
    assert.equal(env.lastRun('master~hb').result, 'skipped-running');
  } finally {
    env.cleanup();
  }
});

test('when no unit could be started nothing else would say so: the tick exits 1', async () => {
  const env = setupEnv({ stubState: null });
  try {
    env.item('hb', job());
    env.stubRun({ code: 1, stderr: 'Failed to find executable tool: No such file or directory' });
    const res = await dueTick(env);
    assert.equal(res.code, 1);
    assert.match(runLine(res), /^<3>run .* result=failed exit=1 reason="Failed to find executable tool/);
  } finally {
    env.cleanup();
  }
});

test('a program with a slash is taken from the agency folder, and refused when missing or not executable', async () => {
  const env = setupEnv();
  try {
    const script = join(env.agency, 'step');
    env.item('hb', job({ job: { run: ['.agency/step', 'x'], 'timeout-minutes': 5 } }));
    const checked = await validateFile(join(env.scheduled, 'hb.jsonc'));
    assert.ok(checked.value, 'a warning, so the item stays armed and fails loudly');
    assert.deepEqual(checked.problems.map((p) => [p.severity, p.code]), [['warning', 'run']]);

    let res = await dueTick(env);
    assert.equal(res.code, 1);
    assert.match(runLine(res), /^<3>run .* result=failed reason=".*step does not exist"/);
    fs.writeFileSync(script, '#!/bin/sh\n', { mode: 0o600 });
    res = await tickAt(env, '2026-11-12T13:00:10.000Z');
    assert.match(runLine(res), /step is not executable/);
    assert.deepEqual(env.systemdRunCalls(), []);

    fs.chmodSync(script, 0o700);
    res = await tickAt(env, '2026-11-12T14:00:10.000Z');
    assert.equal(res.code, 0, res.lines.join('\n'));
    const { argv } = env.systemdRunCalls()[0];
    assert.deepEqual(argv.slice(argv.indexOf('--') + 1), [script, 'x']);
    assert.ok(argv.includes('RuntimeMaxSec=5min'));
  } finally {
    env.cleanup();
  }
});

test('an item 0.3.0 called invalid is read again: a cached parse of an older schema is not reused', async () => {
  const env = setupEnv();
  try {
    env.item('hb', job());
    await tickAt(env, '2026-11-12T11:00:00.000Z');
    // What 0.3.0 leaves behind: no parser number, and the item invalid for its unknown key.
    const intake = env.intake();
    delete intake.parser;
    for (const f of Object.values(intake.files)) Object.assign(f, { valid: false, enabled: false, armedSince: null, run: undefined });
    fs.writeFileSync(join(env.state, 'intake.json'), JSON.stringify(intake));
    await tickAt(env, '2026-11-12T12:00:10.000Z');
    assert.equal(env.systemdRunCalls().length, 1);
  } finally {
    env.cleanup();
  }
});

test('when the state cannot be committed nothing runs: the next tick decides the hour again', async () => {
  const env = setupEnv();
  try {
    env.item('hb', job());
    await tickAt(env, '2026-11-12T11:00:00.000Z');
    // The commit's own temporary name is taken by a folder, so the write fails.
    const blocker = join(env.state, `.heartbeat.json.${process.pid}.tmp`);
    fs.mkdirSync(blocker);
    const res = await tickAt(env, '2026-11-12T12:00:10.000Z');
    assert.equal(res.code, 1);
    assert.deepEqual(env.systemdRunCalls(), []);
    fs.rmdirSync(blocker);
    await tickAt(env, '2026-11-12T12:10:00.000Z');
    assert.equal(env.systemdRunCalls().length, 1);
    assert.equal(JSON.parse(fs.readFileSync(join(env.state, 'heartbeat.json'), 'utf8')).machineId, MACHINE_ID);
  } finally {
    env.cleanup();
  }
});

test('scheduled run executes a disabled run item now, needs no inbox, and returns its exit code', async () => {
  const env = setupEnv({ stubState: { state: 'failed' } });
  try {
    env.item('hb', job({ enabled: false }));
    const ctx = { ...env.ctx, inbox: null };
    assert.equal(await runMain(['hb'], ctx), 0, env.err.join(''));
    assert.match(env.out.join(''), /^run item=master:hb .* result=ok/);
    assert.match(env.err.join(''), new RegExp(`journalctl --user -fu ${HB}`));
    assert.equal(env.lastRun('master~hb').by, 'scheduled-run');
    env.stubRun({ code: 3 });
    assert.equal(await runMain(['hb', '--json'], ctx), 3);
    assert.deepEqual(JSON.parse(env.out.at(-1)), { id: 'master:hb', unit: HB, result: 'failed', exit: 3 });
    assert.deepEqual(env.records(), []);
  } finally {
    env.cleanup();
  }
});

test('ls and show print the kind, the last result with its age, and the heartbeat\'s age', async () => {
  const env = setupEnv();
  try {
    env.item('hb', job());
    env.item('words', hourly({ enabled: false }));
    const ctx = { ...env.ctx, now: () => new Date('2026-11-12T12:20:10.000Z') };
    await lsMain([], ctx);
    assert.match(env.out.join(''), /^heartbeat: no tick yet$/m);
    assert.match(env.out.join(''), /^master:hb .* run {2}last: never run$/m);
    await dueTick(env);
    env.out.length = 0;
    await lsMain([], ctx);
    assert.match(env.out.join(''), /^heartbeat: last tick 20 min ago$/m);
    assert.match(env.out.join(''), /^master:hb .* run {2}last: ok 20 min ago$/m);
    assert.match(env.out.join(''), /^master:words .* prompt$/m);
    env.out.length = 0;
    assert.equal(await showMain(['master:hb'], ctx), 0);
    const shown = env.out.join('');
    assert.match(shown, /^kind: run$/m);
    assert.match(shown, /^run: \["tool","--flag","\$HOME a"\] \(at most 60 min\)$/m);
    assert.match(shown, /^last: ok 20 min ago$/m);
    assert.match(shown, new RegExp(`^log: journalctl --user -u ${HB}$`, 'm'));
  } finally {
    env.cleanup();
  }
});

test('schema: run is 1-64 non-empty strings; timeout-minutes is 1-360, only with run, default 60', () => {
  assert.deepEqual(errorsOf({ run: ['x'], 'timeout-minutes': 360 }), []);
  assert.equal(parseItem(JSON.stringify(job())).value.job['timeout-minutes'], 60);
  for (const run of ['x', [], [''], ['x', 1], ['a\0b'], Array(65).fill('x')]) assert.match(errorsOf({ run })[0], /"job\.run" must be an array/, JSON.stringify(run));
  for (const minutes of [0, 361, 1.5, '60', null]) assert.match(errorsOf({ run: ['x'], 'timeout-minutes': minutes })[0], /from 1 to 360/, String(minutes));
  assert.match(errorsOf({ prompt: 'x', 'timeout-minutes': 5 })[0], /only with "job\.run"/);
  assert.match(errorsOf({ prompt: 'x', run: ['x'] })[0], /exactly one of "prompt", "prompt-file" or "run"/);
  assert.match(errorsOf({ run: ['x'], timeout: 5 })[0], /was removed: write "timeout-minutes"/);
});

test('unit names: a nested agency\'s slashes become dashes, and nothing systemd refuses is left', () => {
  assert.equal(runUnit('mecattaf/dotfiles', 'x'), 'scheduled-run-mecattaf-dotfiles-x.service');
  assert.equal(runUnit('a b/c', 'x'), 'scheduled-run-a_b-c-x.service');
});
