// tick.mjs — the heartbeat tick (docs/scheduled.md, A tick), in phases 0-10.
//
// It decodes the cron times of every agency's .agency/scheduled/*.jsonc. A due `prompt` item becomes one
// occurrence record in the superagent's inbox; the tick withdraws its own records of items no longer enabled
// and starts the floor's systemd user unit when records wait. A due `run` item is returned in `runs`: the
// caller starts it (run.mjs) after the state is committed and the lock is gone, so a tick cut short never
// runs an instant twice. It holds no superagent logic: it opens no orchestrator database, calls no floor
// API, and asks systemctl only to show and start the floor's unit.

import { join, dirname, basename, sep } from 'node:path';
import { statSync } from 'node:fs';
import { readFile, readdir, stat, open, unlink, mkdir, link } from 'node:fs/promises';
import { performance } from 'node:perf_hooks';
import { discover } from './discover.mjs';
import { validateFile } from './validate.mjs';
import { instantsBetween } from './cron.mjs';
import { unitRunner, floorState, wake, LIVE } from './floor.mjs';
import { writeAtomic } from './atomic.mjs';
import { runsDir } from './run.mjs';
import { HEARTBEAT, handOff, makeRecord, readRecord, recordProblem, waiting, withdraw } from './inbox.mjs';

/** This boot's id, or null off Linux. */
async function currentBoot() {
  try { return (await readFile('/proc/sys/kernel/random/boot_id', 'utf8')).trim() || null; } catch { return null; }
}

/** A process's start time in clock ticks since boot (field 22 of /proc/PID/stat), or null. */
export async function processStart(pid) {
  try {
    const stat = await readFile(`/proc/${pid}/stat`, 'utf8');
    return stat.slice(stat.lastIndexOf(')') + 2).split(' ')[19] ?? null;
  } catch { return null; }
}

/**
 * Whether the lock text `content` names a holder that still runs.
 * The text is `PID BOOT START` (older locks hold the PID alone). A lock written
 * in another boot is stale: after a power cut its PID usually belongs to some
 * other process, so a liveness check alone would wait on it forever (found by
 * the VM check's power cut). Within a boot, a PID whose start time differs was
 * reused and is stale too.
 */
export async function holderAlive(content, { boot, start = processStart } = {}) {
  const [pidText, lockBoot, lockStart] = content.trim().split(/\s+/);
  const pid = parseInt(pidText, 10);
  if (!pid || Number.isNaN(pid)) return false;
  if (lockBoot && boot && lockBoot !== boot) return false;
  try {
    process.kill(pid, 0);
  } catch (e) {
    if (e.code !== 'EPERM') return false;
  }
  if (lockStart) {
    const now = await start(pid);
    if (now !== null && now !== lockStart) return false;
  }
  return true;
}

/**
 * Acquire an exclusive lock on lockPath: O_EXCL create holding
 * `PID BOOT START`, a stale-holder check, and a blocking retry loop.
 *
 * @param {string} lockPath
 * @param {object} [opts]
 * @param {number} [opts.retryIntervalMs=25]
 * @param {number} [opts.timeoutMs=60000]
 * @returns {Promise<() => Promise<void>>} Release function
 */
export async function acquireLock(lockPath, { retryIntervalMs = 25, timeoutMs = 60000, boot: bootOpt } = {}) {
  await mkdir(dirname(lockPath), { recursive: true, mode: 0o700 });
  const start = Date.now();
  const boot = bootOpt === undefined ? await currentBoot() : bootOpt;
  const mine = [process.pid, boot ?? '-', (await processStart(process.pid)) ?? '-'].join(' ');

  // The lock is created complete: its text is written and fsynced under a
  // private name, then link()ed into place, which fails with EEXIST while
  // another holder has it. So a lock file is never seen empty half-written
  // (test/lock.test.mjs), and an empty one can only be damage.
  const tmp = `${lockPath}.${process.pid}.tmp`;
  {
    const fh = await open(tmp, 'w', 0o600);
    try {
      await fh.writeFile(`${mine}\n`);
      await fh.sync();
    } finally {
      await fh.close();
    }
  }

  while (true) {
    try {
      await link(tmp, lockPath);
      try { await unlink(tmp); } catch {}

      return async function releaseLock() {
        // Remove only our own lock, never one a later tick holds.
        try {
          if ((await readFile(lockPath, 'utf8')).trim() === mine) await unlink(lockPath);
        } catch {}
      };
    } catch (err) {
      if (err.code !== 'EEXIST') {
        try { await unlink(tmp); } catch {}
        throw err;
      }

      // The lock file exists: take it over only from a holder that no longer runs.
      try {
        const content = await readFile(lockPath, 'utf8');
        const normalized = content.replace(/(^|\s)-(?=\s|$)/g, '$1');
        if (!(await holderAlive(normalized, { boot }))) {
          // Unlink only the text we judged, not a lock another tick just took.
          if ((await readFile(lockPath, 'utf8')) === content) {
            await unlink(lockPath);
            continue;
          }
        }
      } catch {}

      if (timeoutMs && Date.now() - start > timeoutMs) {
        try { await unlink(tmp); } catch {}
        throw new Error(`Timed out waiting for lock on ${lockPath}`);
      }

      await new Promise((resolve) => setTimeout(resolve, retryIntervalMs));
    }
  }
}

/** The stat tuple a problem is logged once for: identity, content and permissions. */
const statKey = (st) => st ? [st.dev, st.ino, st.size, st.mtimeNs, st.mode, st.uid].map(String).join('/') : '-';
const statKeyOf = (p) => { try { return statKey(statSync(p, { bigint: true })); } catch { return '-'; } };

/**
 * What an invalid entry is logged once for: its revision, or, when it failed before its bytes were read
 * (ownership, mode, size, not a regular file), its first error and stat tuple.
 */
const invalidKey = (e) => e ? (e.revision ?? e.invalidKey ?? null) : null;

/** Raised when the item schema grows: a cached parse from an older schema is not reused (0.4.0 added `run`). */
const PARSER = 2;

const TEMP_MAX_AGE_MS = 60 * 60 * 1000;

/**
 * Unlink what a killed tick left behind (TimeoutStartSec, a power cut): `<inbox>/.tmp/*` and the state dir's
 * `.tick.lock.<pid>.tmp` and `.<file>.<pid>.tmp`, all older than 1 h. Run under the lock; a live writer's
 * temporary file is seconds old.
 */
async function sweepTemporaries(dirs, nowMs) {
  for (const { dir, match } of dirs) {
    let names;
    try { names = await readdir(dir); } catch { continue; }
    for (const name of names) {
      if (!match(name)) continue;
      try {
        const st = await stat(join(dir, name));
        if (st.isFile() && nowMs - st.mtimeMs > TEMP_MAX_AGE_MS) await unlink(join(dir, name));
      } catch {}
    }
  }
}

/** One intake entry: the cached parse of one item file, keyed by path in intake.json. */
function entryOf(f, st, v, prev, { now, lastTick }) {
  const valid = Boolean(v.value);
  const enabled = valid && v.value.enabled === true;
  let armedSince = null;
  if (valid && enabled) {
    if (prev?.valid && prev.enabled && prev.armedSince) armedSince = prev.armedSince;
    // Fixed after being invalid: anchored to lastTick, so the latest missed instant is still due.
    else if (prev && !prev.valid) armedSince = lastTick.toISOString();
    // New, or enabled now: instants before this tick never fire (T10), unless the file was written after
    // the last tick: then it is armed when written, so an item enabled between two hourly timer ticks
    // fires the instants after the edit at the next tick. The first tick has lastTick = now.
    else {
      const written = typeof st.mtimeNs === 'bigint' ? Number(st.mtimeNs / 1000000n) : Number(st.mtimeMs);
      const edited = written > lastTick.getTime() && written < now.getTime();
      armedSince = (edited ? new Date(written) : now).toISOString();
    }
  }
  return {
    id: f.id,
    dev: String(st.dev),
    ino: String(st.ino),
    size: Number(st.size),
    mtimeNs: String(st.mtimeNs),
    mode: String(st.mode),
    uid: String(st.uid),
    revision: v.revision ?? null,
    invalidKey: !valid && !v.revision
      ? (() => { const e = (v.problems || []).find((p) => p.severity === 'error'); return `${e?.code ?? 'error'}:${e?.message ?? ''}:${statKey(st)}`; })()
      : null,
    problems: v.problems || [],
    firstSeen: prev?.firstSeen || now.toISOString(),
    armedSince,
    valid,
    enabled,
    promptFile: Boolean(v.value?.job?.['prompt-file']),
    name: v.value?.name ?? null,
    on: v.value?.on ?? {},
    text: v.prompt ?? null,
    run: v.value?.job?.run ?? null,
    timeoutMinutes: v.value?.job?.['timeout-minutes'] ?? null,
  };
}

// Mode and owner too: a chmod or chown changes neither content nor mtime, and an item must stay ours and not
// group- or world-writable (validate.mjs). An entry written before these fields existed is parsed once more.
const sameStat = (prev, st) => prev && prev.dev === String(st.dev) && prev.ino === String(st.ino)
  && prev.size === Number(st.size) && prev.mtimeNs === String(st.mtimeNs)
  && prev.mode === String(st.mode) && prev.uid === String(st.uid);

/**
 * Execute one tick pass.
 *
 * @param {object} ctx Context from makeContext()
 * @param {object} [opts]
 * @param {Date|string} [opts.now] Clock override
 * @param {string} [opts.stateDir] Heartbeat state (heartbeat.json, intake.json, .tick.lock)
 * @param {string} [opts.inbox] The superagent's inbox (required)
 * @param {string|null} [opts.floorUnit] The floor's systemd user unit; null: never call systemctl
 * @param {string} [opts.home] Agency discovery root, agency id `master`
 * @param {(argv: string[]) => Promise<{code: number, stdout: string, stderr: string}>} [opts.run] systemctl runner
 * @returns {Promise<{code: number, lines: string[], runs?: object[]}>} `runs`: the due `run` items, for run.mjs
 */
export async function tick(ctx, { now: nowOpt, stateDir: stateDirOpt, inbox: inboxOpt, floorUnit: floorOpt, home: homeOpt, run: runOpt } = {}) {
  const passStart = performance.now();
  const stateDir = stateDirOpt || ctx.stateDir;
  const inbox = inboxOpt || ctx.inbox;
  const floorUnit = floorOpt === undefined ? (ctx.floorUnit ?? null) : floorOpt;
  const home = homeOpt || ctx.home;
  if (!inbox) throw new Error('--inbox is required');

  const now = nowOpt
    ? (nowOpt instanceof Date ? nowOpt : new Date(nowOpt))
    : (typeof ctx.now === 'function' ? ctx.now() : new Date());
  if (Number.isNaN(now.getTime())) throw new Error(`Invalid now timestamp: ${nowOpt}`);

  const lines = [];
  const run = runOpt || unitRunner(ctx.systemctl, { ...process.env, ...(ctx.env || {}) });

  // Phase 0: lock.
  await mkdir(stateDir, { recursive: true, mode: 0o700 });
  const releaseLock = await acquireLock(join(stateDir, '.tick.lock'));

  try {
    await sweepTemporaries([
      { dir: join(inbox, '.tmp'), match: () => true },
      { dir: stateDir, match: (n) => n.startsWith('.') && n.endsWith('.tmp') },
      { dir: runsDir(stateDir), match: (n) => n.startsWith('.') && n.endsWith('.tmp') },
    ], Date.now()); // the wall clock, never --now: a writer's file is seconds old in real time

    // Phase 1: guard. State from another machine or a newer major version is never overwritten.
    let hostMachineId;
    try {
      hostMachineId = (await readFile(ctx.machineIdFile, 'utf8')).trim();
    } catch {
      hostMachineId = 'unknown';
    }
    const heartbeatPath = join(stateDir, 'heartbeat.json');
    const intakePath = join(stateDir, 'intake.json');
    const readState = async (p) => {
      try {
        return JSON.parse(await readFile(p, 'utf8'));
      } catch (err) {
        if (err.code === 'ENOENT') return null;
        throw Object.assign(err, { statePath: p });
      }
    };
    let heartbeat, intake;
    try {
      heartbeat = await readState(heartbeatPath);
      intake = await readState(intakePath);
    } catch (err) {
      lines.push(`<3>guard error reading ${err.statePath.split(sep).pop()}: ${err.message}`);
      return { code: 1, lines };
    }
    for (const state of [heartbeat, intake]) {
      if (state && typeof state.v === 'number' && Math.floor(state.v) > 1) {
        lines.push(`<3>guard higher state version: v=${state.v}`);
        return { code: 1, lines };
      }
    }
    if (heartbeat?.machineId && hostMachineId && heartbeat.machineId !== hostMachineId) {
      lines.push('<3>guard machine-id differs: state from another host');
      return { code: 1, lines };
    }

    const isFirstTick = heartbeat === null;
    const lastTick = isFirstTick ? now : new Date(heartbeat.lastTick);

    // Phase 2: intake. Unchanged files reuse their cached parse; a file written within 2 s keeps its last one.
    const discStart = performance.now();
    const disc = await discover({ home, uid: ctx.uid });
    const discover_ms = Math.round(performance.now() - discStart);

    // A folder discovery could not read hides its items, it does not remove them: their previous parse is
    // carried and their waiting records are kept, as for a file whose stat fails.
    const unreadable = disc.unreadable || [];
    const within = (dir, p) => p === dir || p.startsWith(dir.endsWith(sep) ? dir : dir + sep);
    const shadowed = (p) => unreadable.some((u) => within(u.path, p));

    const prevAgencies = intake?.agencies || {};
    const currentAgencies = {};
    for (const ag of disc.agencies) {
      if (!prevAgencies[ag.id]) {
        lines.push(`<5>new-agency agency=${ag.id} root=${ag.root}`);
        currentAgencies[ag.id] = { firstSeen: now.toISOString(), root: ag.root };
      } else {
        currentAgencies[ag.id] = prevAgencies[ag.id];
      }
    }
    for (const [id, ag] of Object.entries(prevAgencies)) {
      if (!currentAgencies[id] && typeof ag?.root === 'string' && shadowed(join(ag.root, '.agency', 'scheduled'))) currentAgencies[id] = ag;
    }

    const prevFiles = intake?.files || {};
    const cacheCurrent = intake?.parser === PARSER;
    const currentFiles = {};
    const items = [];

    const discovered = new Set(disc.files.map((f) => f.path));
    let discoverFaulted = false;
    for (const u of unreadable) {
      const carried = Object.entries(prevFiles).filter(([p, prev]) => !discovered.has(p) && within(u.path, p) && prev?.id);
      // A folder that hid nothing known (a stray unreadable folder in the walk) is not a fault.
      if (!u.scheduled && carried.length === 0) continue;
      lines.push(`<4>discover unreadable path=${u.path} error=${u.code}`);
      discoverFaulted = true;
      for (const [p, prev] of carried) {
        if (currentFiles[p]) continue;
        const problems = [{ severity: 'warning', code: 'stat', line: 0, col: 0, message: `folder unreadable (${u.code}); previous parse used` },
          ...(prev.problems || []).filter((q) => q.code !== 'stat')];
        const colon = prev.id.lastIndexOf(':');
        const file = { agency: prev.id.slice(0, colon), root: dirname(dirname(dirname(p))), stem: basename(p, '.jsonc'), id: prev.id, path: p };
        currentFiles[p] = { ...prev, problems };
        items.push({ ...prev, file, problems });
      }
    }

    // Problems of files discovery skips (a bad stem, ~/master/.agency, a writable .agency/) are logged once.
    const prevNotices = new Set(Array.isArray(intake?.notices) ? intake.notices : []);
    const notices = [];
    for (const p of disc.problems) {
      if (p.code === 'io' || discovered.has(p.path)) continue;
      const key = `${p.code}\0${p.path}\0${statKeyOf(p.path)}`;
      if (notices.includes(key)) continue;
      notices.push(key);
      if (!prevNotices.has(key)) lines.push(`<4>invalid path=${p.path} reason=${p.code}`);
    }

    for (const f of disc.files) {
      const prev = prevFiles[f.path];
      let st;
      try {
        st = statSync(f.path, { bigint: true });
      } catch (err) {
        // Gone since discovery: removed. Any other error (EACCES, EIO, a busy mount) is not a removal: the
        // previous parse is carried, or its waiting record would be withdrawn (Zen second opinion #2).
        if (err?.code !== 'ENOENT' && prev) {
          const problems = [{ severity: 'warning', code: 'stat', line: 0, col: 0, message: `stat failed (${err?.code ?? 'error'}); previous parse used` },
            ...(prev.problems || []).filter((p) => p.code !== 'stat')];
          currentFiles[f.path] = { ...prev, problems, id: f.id };
          items.push({ ...prev, file: f, problems });
        }
        continue;
      }

      // Young means written within 2 s of now, either side. A mtime further in the future was set under a clock
      // that has since gone back: the file is not being written now, so it is read (found by the VM check).
      const age = now.getTime() - Number(st.mtimeMs);
      if (age > -2000 && age < 2000) {
        const young = { severity: 'warning', code: 'young', line: 0, col: 0, message: 'File is younger than 2s; previous parse used' };
        if (prev) {
          const problems = [young, ...(prev.problems || []).filter((p) => p.code !== 'young')];
          currentFiles[f.path] = { ...prev, problems, id: f.id };
          items.push({ ...prev, file: f, problems });
        } else {
          // No stat is cached for a file never parsed, so the next pass parses it (C3.4 in test/ingest.test.mjs).
          const placeholder = { id: f.id, dev: null, ino: null, size: null, mtimeNs: null, revision: null, problems: [young],
            firstSeen: now.toISOString(), armedSince: null, valid: false, enabled: false, placeholder: true };
          currentFiles[f.path] = placeholder;
          items.push({ ...placeholder, file: f });
        }
        continue;
      }

      // A prompt-file is read at each tick: an item that names one is never served from the cache.
      // Nor is one that failed before its bytes were read: a chmod changes no field of the stat tuple.
      if (cacheCurrent && sameStat(prev, st) && !prev.promptFile && !prev.placeholder && prev.revision) {
        // The cached parse, without the warnings of a pass that could not read the file.
        const problems = (prev.problems || []).filter((p) => p.code !== 'stat' && p.code !== 'young');
        currentFiles[f.path] = { ...prev, problems, id: f.id };
        items.push({ ...prev, problems, file: f });
        continue;
      }

      const v = await validateFile(f.path, { uid: ctx.uid, now });
      const entry = entryOf(f, st, v, prev, { now, lastTick });
      if (!entry.valid && invalidKey(entry) !== invalidKey(prev)) {
        const first = entry.problems.find((p) => p.severity === 'error') || { line: 0, col: 0, code: 'error' };
        if (entry.revision) lines.push(`<4>invalid item=${f.id} rev=${entry.revision} at=${first.line}:${first.col}`);
        else lines.push(`<4>invalid item=${f.id} reason=${first.code}`);
      }
      currentFiles[f.path] = entry;
      items.push({ ...entry, file: f });
    }

    // Phase 4: decode. Per valid, enabled item: one record for the latest instant in (max(lastTick, armedSince), now].
    const clockWentBack = now.getTime() < lastTick.getTime();
    const due = [];
    if (clockWentBack) {
      lines.push('<4>clock went back');
    } else if (!isFirstTick) {
      for (const it of items) {
        if (!it.valid || !it.enabled || !(it.on?.schedule?.length > 0) || !(it.text || it.run)) continue;
        const anchor = new Date(Math.max(lastTick.getTime(), it.armedSince ? new Date(it.armedSince).getTime() : 0));
        const instants = instantsBetween(it.on.schedule, anchor, now);
        if (instants.length === 0) continue;
        due.push({ it, instant: instants[instants.length - 1], missed: instants.length - 1 });
      }
    }

    // Phase 5: hand off the prompt items. The run items wait for the commit.
    let handOffFaulted = false;
    for (const { it, instant, missed } of due) {
      if (it.run) continue;
      const record = makeRecord({
        kind: 'schedule', namespace: it.file.agency, item: it.file.stem, name: it.name ?? undefined,
        cwd: it.file.root, file: it.file.path, due: instant, missed, revision: it.revision, text: it.text,
        by: HEARTBEAT, at: now,
      });
      const problem = recordProblem(record);
      if (problem) {
        lines.push(`<3>decode item=${it.id} due=${instant.toISOString()} result=refused reason=${JSON.stringify(problem)}`);
        handOffFaulted = true;
        continue;
      }
      try {
        const { result } = await handOff(inbox, record);
        lines.push(`<6>decode item=${it.id} due=${instant.toISOString()} result=${result}`);
      } catch (err) {
        lines.push(`<3>decode item=${it.id} due=${instant.toISOString()} error=${JSON.stringify(err.message)}`);
        handOffFaulted = true;
      }
    }

    // Phase 6: floor state, read once and only when a record waits.
    let floor = null;
    if (floorUnit && waiting(inbox).length > 0) floor = await floorState(floorUnit, run);

    // Phase 7: withdraw this heartbeat's records of items no longer valid and enabled, unless the Source reads now.
    if (!(floor && LIVE.has(floor.state))) {
      const known = new Map();
      for (const it of items) known.set(`${it.file.root}\0${it.file.stem}`, it);
      const under = (p) => p === home || p.startsWith(home.endsWith(sep) ? home : home + sep);
      for (const name of waiting(inbox)) {
        const rec = readRecord(inbox, name);
        if (!rec || rec.by !== HEARTBEAT || rec.kind !== 'schedule' || typeof rec.cwd !== 'string' || !under(rec.cwd)) continue;
        if (shadowed(join(rec.cwd, '.agency', 'scheduled'))) continue;
        const it = known.get(`${rec.cwd}\0${rec.item}`);
        if (it?.placeholder || (it?.valid && it.enabled)) continue;
        const reason = !it ? 'removed' : it.valid ? 'disabled' : 'invalid';
        if (withdraw(inbox, name)) lines.push(`<5>withdrawn occurrence=${name.slice(0, -'.json'.length)} reason=${reason}`);
      }
    }

    // Phase 8: commit. A clock that went back keeps lastTick and the cache as they were.
    let commitFaulted = false;
    if (!clockWentBack) {
      try {
        // The intake first: a crash between the two keeps the old lastTick, and re-deciding that window answers
        // `exists` (T3). The other order would arm items first seen in this pass at the next tick.
        await writeAtomic(intakePath, JSON.stringify({ v: 1, parser: PARSER, files: currentFiles, agencies: currentAgencies, notices }, null, 2) + '\n');
        await writeAtomic(heartbeatPath, JSON.stringify({ v: 1, machineId: hostMachineId, lastTick: now.toISOString() }, null, 2) + '\n');
      } catch (err) {
        lines.push(`<3>guard error committing state: ${err.message}`);
        commitFaulted = true;
      }
    }

    // Phase 9: wake.
    const waitingCount = waiting(inbox).length;
    let floorFaulted = false;
    try {
      const res = await wake({ unit: floorUnit, waiting: waitingCount, floor, run });
      lines.push(...res.lines);
      floorFaulted = res.fault;
    } catch (err) {
      lines.push(`<3>floor error=${JSON.stringify(err.message)}`);
      floorFaulted = true;
    }

    // Phase 10: summary.
    const reason = ctx.env?.TRIGGER_UNIT ? 'timer' : 'manual';
    const took_ms = Math.round(performance.now() - passStart);
    lines.push(`<6>pass reason=${reason} took_ms=${took_ms} discover_ms=${discover_ms} agencies=${disc.agencies.length} items=${disc.files.length} waiting=${waitingCount}`);

    // Without a commit the next tick decides this window again, so nothing may run now.
    const runs = commitFaulted ? [] : due.filter(({ it }) => it.run)
      .sort((a, b) => a.instant - b.instant || (a.it.id < b.it.id ? -1 : 1))
      .map(({ it, instant }) => ({ agency: it.file.agency, item: it.file.stem, root: it.file.root, argv: it.run,
        timeoutMinutes: it.timeoutMinutes, revision: it.revision, due: instant, by: HEARTBEAT }));

    return { runs, code: (handOffFaulted || commitFaulted || floorFaulted || discoverFaulted) ? 1 : 0, lines };
  } finally {
    await releaseLock();
  }
}
