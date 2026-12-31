// run.mjs — execute one `run` item as a transient systemd user unit, scheduled-run-<agency>-<item>.service.
//
// systemd supplies the log (journalctl --user -u UNIT), the time limit (RuntimeMaxSec) and the rule that an
// item never overlaps itself (one unit name per item). A failed command leaves a failed unit, which the
// tripwire on user units turns into a marker (modules/failure-surfacing.nix). When no unit was started at
// all, nothing else would say so: that is `fault`, and the tick exits 1 for it.

import { execFile } from 'node:child_process';
import { accessSync, constants, readFileSync, statSync } from 'node:fs';
import { mkdir } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { performance } from 'node:perf_hooks';
import { writeAtomic } from './atomic.mjs';
import { floorState, unitRunner, validUnitName } from './floor.mjs';

/** Where the last result of each run item is kept, one file per item. */
export const runsDir = (stateDir) => join(stateDir, 'runs');
const recordPath = (stateDir, agency, item) => join(runsDir(stateDir), `${agency.replaceAll('/', '+')}~${item}.json`);

export const runUnit = (agency, item) => `scheduled-run-${agency.replaceAll('/', '-').replace(/[^A-Za-z0-9:_.-]/g, '_')}-${item}.service`;

/** Why `word`, a program named by path, cannot run; null when it can, or when PATH decides (no `/`). */
export function programProblem(root, word) {
  if (!word.includes('/')) return null;
  const path = resolve(root, word);
  try {
    if (!statSync(path).isFile()) return `${path} is not a file`;
    accessSync(path, constants.X_OK);
    return null;
  } catch (e) {
    return e.code === 'EACCES' ? `${path} is not executable` : `${path} does not exist`;
  }
}

/** The systemd-run arguments of one run. No `$` expansion: the command gets the strings the item holds. */
export function systemdRunArgv({ unit, root, argv, timeoutMinutes, due, runPath }) {
  const [word, ...rest] = argv;
  return ['--user', '--wait', '--quiet', '--expand-environment=no', `--unit=${unit}`,
    '-p', `WorkingDirectory=${root}`, '-p', `RuntimeMaxSec=${timeoutMinutes}min`,
    ...(runPath ? ['-E', `PATH=${runPath}`] : []), '-E', `SCHEDULED_DUE=${due.toISOString()}`,
    '--', word.includes('/') ? resolve(root, word) : word, ...rest];
}

const firstLine = (s) => String(s || '').split('\n').map((l) => l.trim()).find(Boolean) ?? null;

/** Runs systemd-run and waits for it, however long: the unit has its own time limit. */
function systemdRun(ctx, argv) {
  // systemd-run looks a bare program name up in its own PATH.
  const env = { ...process.env, ...(ctx.env || {}), ...(ctx.runPath ? { PATH: ctx.runPath } : {}) };
  return new Promise((done) => {
    execFile(ctx.systemdRun, argv, { env }, (error, stdout, stderr) => {
      if (!error) done({ code: 0, stderr });
      else if (typeof error.code === 'number') done({ code: error.code, stderr });
      else done({ code: null, stderr: stderr || error.message });
    });
  });
}

/**
 * Run one item now and write its record.
 * @param {object} ctx Context from makeContext()
 * @param {{ agency, item, root, argv, timeoutMinutes, revision, due: Date, by }} job
 * @returns {Promise<{ line: string, unit: string, result: 'ok'|'failed'|'skipped-running', exit: number|null, fault: boolean }>}
 */
export async function runItem(ctx, job, { stateDir = ctx.stateDir } = {}) {
  const unit = runUnit(job.agency, job.item);
  const id = `${job.agency}:${job.item}`;
  const clock = () => (ctx.now?.() ?? new Date()).toISOString();
  const startedAt = clock();
  const from = performance.now();
  let result = 'failed', exit = null, reason = null, fault = false;

  const refused = validUnitName(unit) ? programProblem(job.root, job.argv[0]) : `invalid unit name ${unit}`;
  if (refused) {
    reason = refused;
    fault = true;
  } else {
    const systemctl = unitRunner(ctx.systemctl, { ...process.env, ...(ctx.env || {}) });
    // A failed unit keeps its name until it is reset. This leaves a running one alone.
    await systemctl(['--user', 'reset-failed', unit]);
    const res = await systemdRun(ctx, systemdRunArgv({ ...job, unit, runPath: ctx.runPath }));
    if (res.code === 0) {
      result = 'ok';
      exit = 0;
    } else if (/already loaded/.test(res.stderr)) {
      result = 'skipped-running';
    } else {
      exit = res.code;
      const after = await floorState(unit, systemctl);
      // No failed unit: systemd-run itself could not start one.
      fault = after.state !== 'failed';
      reason = fault ? (firstLine(res.stderr) ?? `unit ${after.state}`) : after.info.child;
    }
  }

  const took = Math.round((performance.now() - from) / 1000);
  const level = { ok: 6, 'skipped-running': 4, failed: 3 }[result];
  let line = `<${level}>run item=${id} unit=${unit} result=${result}${exit ? ` exit=${exit}` : ''}`
    + `${reason && reason !== `exit:${exit}` ? ` reason=${JSON.stringify(reason)}` : ''} took_s=${took}`;
  try {
    await mkdir(runsDir(stateDir), { recursive: true, mode: 0o700 });
    await writeAtomic(recordPath(stateDir, job.agency, job.item), JSON.stringify({ v: 1, id, unit, due: job.due.toISOString(),
      by: job.by, revision: job.revision, result, exit, reason, startedAt, endedAt: clock() }, null, 2) + '\n');
  } catch (e) {
    line = `<3>${line.slice(3)} record_error=${JSON.stringify(e.message)}`;
    fault = true;
  }
  return { line, unit, result, exit, fault };
}

/** The last record of an item, or null. */
export function lastRun(stateDir, agency, item) {
  try { return JSON.parse(readFileSync(recordPath(stateDir, agency, item), 'utf8')); } catch { return null; }
}

/** `2026-12-31T04:00:00Z` as `12 min ago`, `5 h ago` or `3 d ago`. */
export function age(iso, now) {
  const minutes = Math.max(0, Math.round((now.getTime() - Date.parse(iso)) / 60_000));
  if (minutes < 120) return `${minutes} min ago`;
  return minutes < 48 * 60 ? `${Math.round(minutes / 60)} h ago` : `${Math.round(minutes / 1440)} d ago`;
}

/** `ok 5 h ago`, `failed (exit 3) 5 h ago`, or `never run`. */
export function lastText(record, now) {
  if (!record) return 'never run';
  return `${record.result}${record.exit ? ` (exit ${record.exit})` : ''} ${age(record.endedAt, now)}`;
}
