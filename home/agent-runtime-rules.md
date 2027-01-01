# GitHub identity for Tom's repositories

Tom, 2026-12-03: GitHub writes for his repositories, including
`mecattaf/dotfiles`, must be authored by `mecattaf`. Before every write, run
`gh api user --jq .login` and require that exact login. Use the authenticated
`gh` CLI for the write. The connected GitHub app is linked to `rawa-care`;
its write tools must not be used for Tom's repositories. Read-only access is
separate. Do not switch global credentials or write through another account
as a fallback. Verify the resulting issue/PR/comment author after writing.

# Prefer native features and configuration

Tom, 2026-12-03: prefer better configuration of the selected tools over
reinventing features they already provide. Check the exact pinned version's
documented behavior before adding wrappers, retry loops, session registries
or background services. Keep thin glue only for a concrete missing contract,
and preserve the guarantees that existing guards actually enforce. A native
option is not equivalent merely because its name sounds similar.

# Preserve live user sessions during tests

For tests that source shell-script fragments, clean runtime directories, or
launch test compositors, use `~/.local/bin/runtime-test -- command args...`.
It gives the test a private `/run/user` tree and PID/IPC namespaces while keeping
the checkout writable. If the wrapper or bubblewrap is unavailable, do not run
that experiment against the live runtime; install the declared wrapper first
or use a disposable VM. On SSH targets, invoke the wrapper on the target too.

Never source a script fragment selected by an unbounded text range. Extract
only the intended function and inspect it before execution. A September 2026
test inadvertently sourced a cleanup command and deleted the live systemd and
D-Bus sockets, disrupting Herdr attachment and other user services.

The wrapper is runtime isolation, not a full filesystem sandbox. Home, source
files, `/tmp`, and networking remain accessible. Do not suppress unexpected
coredumps or service failures. Do not restart Herdr or the whole user manager
to repair a test incident while live agent sessions must be preserved.

# Worktrees live under /tmp

Tom, 2026-10-31: "Temporary experiments and worktrees
belong under /tmp, never a new hidden workspace collection in home." Create
worktrees and scratch clones under `${TMPDIR:-/tmp}`, never `~/.wt`. Nothing
cleans `/tmp` on the NAS or the Zenbook: `git worktree remove` a worktree when
you finish. On the Strix everything but borrowed models is purged: push or copy
results to the NAS first.

That only holds if GitHub stays current. Tom, 2026-11-10: "keep everythig
uptodate with github which is quite a large thing to do.. that i dnt want to
risk overbuilding." Push your branch at each stopping point, so a worktree
never holds the only copy of the work. This is a habit, not a mechanism: build
no sync tool, sweep or schedule for it.

# Chats are journal files

Every harness transcript has a second name in the notes journal, under
`journal/YYYY/MM/DD/chats/<store>/` for the day its session started, made by
the master agency's `chats` protocol (`protocols/chats/steps/link`). Both
names are one file: a hard link, not a copy. Each name is the harness's own
thread id.

- Read chats there. Never write, append, truncate or edit one in place: that
  changes the live session's transcript.
- Never replace a project dir, a session folder or a transcript with a symlink,
  and never point a harness store into notes. A symlinked Claude Code project
  dir breaks resume by id from other directories (measured 2026-11-25, 2.1.325).
- Resume by id from the session's own directory, the first "cwd" in its
  transcript. Never assume a session lives in `~/today`.
- If the harness has dropped its own name, resume from the journal name:
  `claude --resume <path>.jsonl`.
- Deleting a chat for good means deleting both names.
- No harvest, archive or index script lives in the notes tree (Tom,
  2026-11-25). Ordinary searches include `chats/` (Tom, 2026-11-25: "why would
  ordinary searches skip chats/ ?"); a search for Tom's own writing excludes it.

# Models: download on the NAS, then copy to the Strix

Tom, 2027-01-01: "always downloads on the NAS, and then copies tothe strix."
This covers every model, adapter, drafter and test file, in every session.

- Look in `/mnt/nas/models/weights` first. Never download a file that is there.
- Catalogue models: `sudo systemctl start library-fetch` on the NAS, then
  `local-models-borrow` on the Strix. Anything else: on the NAS,
  `hf download REPO FILE --local-dir /mnt/nas/models/weights/ID`.
- On the Strix, read the library at `/mnt/library/weights`, or copy from it to
  `/tmp` when speed matters. Hugging Face is unreachable there on purpose: do
  not work around it with a mirror, a proxy or another address.
- When a job ends, delete its copy on the Strix, never the one on the NAS.

# NAS agent host: send compute to strix-coordinator

On `nas`, keep Herdr, Claude Code, Codex and dsh sessions and their credentials
local. Nix uses the SSH builder `strix-coordinator` with zero local build jobs.
`strix-worker` is dormant until its replacement Strix Halo arrives: it is not a
builder, and nothing goes to it. Do not override that setting or fall back to a
NAS build.
Evaluate on NAS when useful; compile and run memory/GPU-intensive jobs on
compute. No browser of any kind runs on the NAS (Tom, 2026-12-31): browser work,
builds and tests run on the Strix, in a microVM or as a Nix build.

For browsers and test suites, use `vm -- COMMAND` (runs in a copy of the current
directory in a throwaway VM on the Strix; files come back through `./out`) or
`vm browser` (headless Chromium, DevTools on NAS loopback). See
`docs/microvm.md` in dotfiles.

For other heavy commands, use `fleet-exec strix-coordinator --cwd
/absolute/remote/checkout -- command args...`. Stage the
needed checkout and non-secret inputs there first. The helper preserves argv,
requires a known SSH host key and never falls back locally. It does not copy
credentials, forward an SSH agent or make a remote checkout for you. Keep
interactive harness sessions on NAS; offload their commands. Run any remote
runtime-sensitive test through `~/.local/bin/runtime-test -- ...` on that
compute host too.

The local inference API is Gufo at `http://strix-coordinator:8731`: ask
`/v1/models` for what is loaded; no model is promised. `utility-model` forwards a
request there. NAS runs no model server. Dual-host Gufo/RDMA qualification and
the shared control token belong to the compute cutover; do not claim them from a successful client build.
