# Domicile clipboard + Clipvault coexistence proof

3 December 2026. **PASS** in a private Strix runtime using the cached deployed
Domicile package and the separately built linked-SQLite Clipvault binary.
No Zenbook connection, live clipboard access, fleet activation, service
restart, agency work or new build occurred. All payloads were synthetic.

## The useful answer

Domicile can continue to own normal Wayland clipboard behavior and its native
memory history while a passive `wl-paste --watch clipvault store` sidecar writes
durable history. In this fixture, both captured the same text/image, native
history restoration still worked, database replication did not change the
active selection, and stopping the sidecar left ordinary copy/paste and native
history working. A NAS database replica does not need to own a clipboard.

There is a separate **existing Domicile selection-lifetime caveat**: an
ordinary Wayland copy's active selection disappeared when its owning process
exited, although both histories retained the bytes. Explicitly restoring the
entry through Domicile's public clipboard API made the compositor serve it,
and the copy then remained readable without the original owner. Clipvault did
not automatically take ownership of the selection, which is correct for a
history-only sidecar.

This verifies coexistence of the proposed roles. It does not claim the whole
client clipboard workflow is deployed or physically qualified.

## Exact components and isolation

- Cached Domicile package:
  `/nix/store/7k90c0gjk2hwbafpl8hn5bjkma2pb87g-domicile-0.0.0`.
- Reported Domicile commit `a7bd6e7092fd1a7ad32a59d31f80a4881042e234`, checked
  engine `1ceb647b0bed`, built 2 December. This matches the deployed pairing
  used in the earlier controlled typing comparison.
- Cached Weston16 headless GL/kiosk, 1440×900, fake seat; Radeon render node
  exposed only through target-side `runtime-test --allow-gpu`.
- Linked Clipvault1.3.0 binary:
  `/nix/store/zngnbc1lzzbanbd0khyxqyk9x4mi5hy2-clipvault-linked-sqlite-proof-1.3.0/bin/clipvault`.
  This is the linked SQLite3.53.3 proof package, **not** the unpatched upstream
  prebuilt binary that embeds an older SQLite.
- wl-clipboard2.3.0 and native sqlite3_rsync3.53.3.
- The wrapper verified PID1 was bwrap, the live user-manager socket was absent,
  and no DRM card/scanout node was exposed. HOME/XDG directories and D-Bus were
  private. No tokens or SSH agent were passed into the test desktop.
- Outer display was `wayland-clipboard-test`. A native Domicile exec recorded
  the actual client environment; clients then used **inner `wayland-1`** and
  the explicit private Domicile IPC socket. This avoids the earlier testbed
  mistake of asking Weston itself for data-control support.
- A throwaway config wrapped normal Manganese's public `Shell(root, desktop)`
  entry solely to expose `desktop.clipboard` to the private CDP controller.
  That is the public SDK contract, not an engine patch or raw private host API.
  Config files lived separately from output files so output writes did not
  trigger config reloads.

Capture command, using an explicit private database:

```text
wl-paste --watch clipvault --database <private>/history.db store
  --max-entries 0 --max-entry-age 0s --max-entry-length 33554432
```

The count/age options preserve the latest requested archive semantics; this
small coexistence test does not repeat the separate retention stress proof.

## Measured functional results

| Check | Result |
| --- | --- |
| Copy 48-byte UTF-8 multiline text through inner wl-copy | Ordinary wl-paste returned exact bytes; Clipvault get returned exact bytes; Domicile public history contained the text as current |
| Terminate that original foreground copy owner | wl-paste exited1 with `Nothing is copied`; both histories retained the payload |
| Restore its native history ID with public `desktop.clipboard.copy(id)` | Exact text became readable again with original source process dead |
| Copy synthetic75-byte4×4 PNG | Ordinary wl-paste and Clipvault get returned exact original bytes; Domicile history identified image4×4 and supplied its thumbnail |
| Terminate PNG owner, then native history restore | Exact PNG remained readable with the source dead |
| Set a third active text and create unrelated contents in a standby database | Active client selection remained the third text |
| Native sqlite3_rsync local origin→standby replica | Three entries replicated byte-for-byte; current selection and complete native history list unchanged |
| Stop wl-paste/Clipvault capture, then copy new text | Ordinary selection and native history still updated; durable database stayed unchanged |
| Restore an older native entry with sidecar stopped | Exact original text returned; native history does not depend on Clipvault |

The private history database had mode0600. The watcher log was empty. Native
replication reported 12,316 bytes sent and 85 received for this tiny database;
this is not a WAN throughput or resource benchmark. Native history IDs and
Clipvault database IDs are separate namespaces; the fixture found each by
content and did not assume their numeric IDs correspond.

The database test used native sqlite3_rsync between two private local database
paths, not an actual NAS connection. It establishes that the database operation
itself does not overwrite the active clipboard or reorder Domicile history.
Reconnect catch-up, network interruption, NAS retention and archive browsing
remain separate proofs/design work.

## Limits worth preserving

**Automatic active-selection persistence is not supplied by this arrangement.**
After the text owner exited, Domicile's public history still marked its last
entry `current=true`, while wl-paste said the active selection was empty. The
public restore API worked immediately. Manganese source excludes the current
entry from selectable historical rows, so that stale-current situation may
also need attention in the dedicated Domicile pass. The graphical picker was
not driven here; this is a measured state mismatch plus source-derived UI
seam, not a fully qualified picker defect.

There is also a known nested-browser boundary: Domicile's own clipboard docs
say that a nested browser uses the host session clipboard, while its tty
backend uses the compositor clipboard. This proof deliberately uses inner
native Wayland clients and public native history; it does **not** qualify the
physical Domicile browser/Chrome/Kitty/Nvim combination or browser copy/paste.
No real application clipboard was touched.

The test uses a small valid PNG, not rich MIME combinations, large images,
sensitive markers or PRIMARY selection. Those remain separate acceptance
tests. It implements neither a Clipvault picker nor a Domicile layout change.

## Evidence and cleanup

- [JSON receipt](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/domicile-clipboard-coexistence-results.json).
- [Probe source](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/probes/domicile-clipboard-coexistence-probe.py).
- [Native environment fixture](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/probes/domicile-clipboard-env.py).
- [Controller stdout/stderr](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/domicile-clipboard-coexistence-probe.log).
- [Full Domicile log](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/domicile-clipboard-coexistence-domicile.log).
- [Watcher log](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/domicile-clipboard-coexistence-watch.log).
- [Weston log](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/domicile-clipboard-coexistence-weston.log).

The first runtime attempt passed. A later read-only process-inspection command
had shell-quoting syntax wrong; it was rerun through fleet-exec's argv-preserving
path. That was not a compositor failure or another runtime attempt.

All owned clients/watcher/desktop/Weston process groups were ended, the wrapper
exited0, and a final exact-path process scan found no surviving test process.
No live user manager/core/service was repaired or restarted. Ordinary private
desktop sensor errors (no battery/ambient light sensor in this fake seat) and
the engine-disconnected diagnostic during deliberate teardown are retained in
the full log rather than suppressed. No unexpected coredump was observed.

Raw private Strix fixture:
`/tmp/domicile-clipboard-coexistence-20261203/run-mr58h7ws`.
It contains only synthetic data and throwaway desktop state, not user profiles.
