#!/usr/bin/env node
// stub-systemd-run.mjs — a fake `systemd-run`: appends its argv and PATH to $STUB_SYSTEMD_RUN_LOG as one JSON
// line and answers with the exit code and stderr of $STUB_SYSTEMD_RUN (JSON; default exit 0). Runs nothing.

import fs from 'node:fs';

fs.appendFileSync(process.env.STUB_SYSTEMD_RUN_LOG, JSON.stringify({ argv: process.argv.slice(2), path: process.env.PATH }) + '\n');
const { code = 0, stderr = '' } = JSON.parse(process.env.STUB_SYSTEMD_RUN || '{}');
if (stderr) process.stderr.write(`${stderr}\n`);
process.exit(code);
