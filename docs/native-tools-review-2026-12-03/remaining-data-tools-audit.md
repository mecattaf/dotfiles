# Remaining data, print, rendering and font tools — 2026-12-03

Read-only review of the canonical dotfiles checkout. No production changes, Zenbook contact, printer requests, model calls, compilation or GitHub writes. Prior first-pass and remaining CLI/services reports were read before this pass. This pass found three bounded correctness seams and one documentation mismatch; none explains terminal typing latency.

## Ranked findings

### 1. Utility intake drop-ins are written after Home Manager reloads systemd

**Confirmed activation ordering; affected behavior is conditional on a new/changed private storage path.** `home/utility-storage.nix:6` schedules `utilityStorage` only after `writeBoundary`. It runs `utility-path --prepare --watch paper --watch speech`. `lib/python/utility_storage.py:49–61` writes private `systemd/user/{paper-daemon.path,speech-queue.path}.d/storage.conf` files that reset and replace `PathChanged`; it does not reload systemd.

The NAS evaluated Home Manager DAG currently sorts `reloadSystemd` **before** `utilityStorage`:

```
... linkGeneration, claudeSettings, installPackages, onFilesChange,
reloadSystemd, retireCrmSkillLinks, utilityStorage
```

The ordering was evaluated with the checkout's exact locked Home Manager `dag.topoSort`, not guessed from attribute names. Evaluated graph saved in `utility-storage-activation-dag.json`. Locked Home Manager revision: `079a3b5d1aa6a719920a51316253b7d6dd22738d`; [reloadSystemd source](https://github.com/nix-community/home-manager/blob/079a3b5d1aa6a719920a51316253b7d6dd22738d/modules/systemd.nix#L490), [DAG implementation](https://github.com/nix-community/home-manager/blob/079a3b5d1aa6a719920a51316253b7d6dd22738d/modules/lib/dag.nix#L98).

Result: the activation's reload cannot observe the drop-in just created later in that activation. This matters when installing a private storage override or changing it; existing correctly loaded paths may work indefinitely. No live manager was inspected or modified, so this is not a claim that today's production watcher is pointed at the wrong directory.

Use the native DAG relationship: `entryBetween [ "reloadSystemd" ] [ "writeBoundary" ]` (arguments are **before, after**). Further validation should check new and changed private paths plus whether a path unit needs restart after a drop-in change; moving the write before the reload establishes only the necessary ordering. Do not add a periodic sweep or a second persistent service.

### 2. artifact-view constructs an invalid local URI for valid snapshot names

**Reproduced on isolated Strix Chrome.** `pkgs/artifact-view.nix:23` concatenates `file://`, `realpath` and `/index.html`. A valid directory name containing `#` or `?` is interpreted as URI syntax. Chrome then loads the wrong path/error document. The argument is shell-quoted correctly; the missing step is URI encoding.

| Snapshot directory | Current concatenation loads fixture | `Path.resolve().as_uri()` loads fixture |
| --- | --- | --- |
| `plain` | yes | yes |
| `hash#snapshot` | no | yes |
| `query?snapshot` | no | yes |

Version tested: **Google Chrome 157.0.8103.78**, cached Nix store executable `/nix/store/45a406ndpmfa81ppqw18lrcfpnfm3lpf-google-chrome-157.0.8103.78/bin/google-chrome-stable`. Test ran through `fleet-exec strix-coordinator --cwd /tmp -- /home/tom/.local/bin/runtime-test -- python3 /tmp/probe-artifact-file-uri-20261203.py` with private HOME and separate browser profiles, headless `--dump-dom`, synthetic files and no existing browser session. Each case checked a unique document marker: Chrome exits zero even for its error page. All six expected outcomes passed. This checks Chrome's URL loading, not graphical app-window sizing or Domicile integration.

Evidence: `probe-artifact-file-uri.py`, `artifact-file-uri-results.json`; raw browser output remains under the fixture root recorded in that JSON on Strix. No build was needed. Recommendation: use the existing standard library URI conversion, preserving local offline assets and bounded Chrome app mode. See [Python Path.as_uri](https://docs.python.org/3/library/pathlib.html#pathlib.Path.as_uri), [file URI standard](https://www.rfc-editor.org/rfc/rfc8089.html), [Chrome headless CLI](https://developer.chrome.com/docs/automation-and-testing/headless-cli).

### 3. Manual raw printer helper defaults to the old LAN address

**Source mismatch; no printer contacted.** `pkgs/brother-print-text.nix:41` defaults `BROTHER_PRINT_TEXT_HOST` to `192.168.1.38`. The declared Brother queue uses the DHCP-pinned address `10.42.0.4` (`modules/printing.nix:56–73`), and the module installs the raw helper (`:175`) while describing its default as the reserved address. No declared `BROTHER_PRINT_TEXT_HOST` override was found outside documentation.

This affects the manual raw-9100 escape hatch when no operator override exists. It does not show that the working paper-daemon/CUPS pipeline is misrouted: that queue already uses `ipp://10.42.0.4:631/ipp/print`. Refresh the helper's default or derive both defaults from one declaration. Keep the automated intake/validation/printer-confirmed receipt route; the print skill explicitly reserves this raw path for manual trivial text.

### 4. Generated font README still promises retired nightly seeding

Documentation only. `pkgs/fontbuilder/lib/package.py:114–115` says `update-center-seed` adds fixed font artifacts to the NAS every night and roots them under `/var/lib/update-center/seeds`. Another comment at `:30` assumes the same retired consumer. The retired update-center mechanism should not be reintroduced to make this sentence true. Refresh the generated instructions to the current explicit fleet process. This review did not prove any missing font artifact or broken build.

## Mechanisms examined and retained

| Area and inspected sources | Assessment |
| --- | --- |
| `pkgs/paper-daemon/render-remote.py`; selected queue, asset, response-validation and receipt paths in `paper-daemon.py`; `home/paper.nix`; `modules/printing.nix` | Bounded JSON/base64 transfer over non-PTY SSH, concurrent stdout/stderr draining, private compute workdir, SHA verification and independent NAS PDF validation preserve concrete guarantees. No native replacement identified that retains all of them. Intentionally pinned IPP, disabled discovery behavior, printer-confirmed receipt, retry/failure retention, quiet hours, explicit morning timer and no periodic intake sweep remain justified. |
| `pkgs/artifact-render.nix`, `pkgs/artifact-view.nix` | Vendored Mermaid/Pandoc/local assets enforce offline snapshots. URI encoding is the actual local viewing seam above. Remote HTML/Tailscale opening is a separate parent-review lane. |
| `pkgs/fontbuilder/default.nix`, `fontbuilder.py`, `lib/instance.py`, `lib/webfonts.py`, `lib/package.py` | Selected source and stage review, not a font rebuild. Exact glyph/metric expectations explain variable-font instancing order, pinned Fira Code/Ligaturizer, original PUA regrafting, post-tool timestamp canonicalization and deterministic tar/zstd. No safe performance change demonstrated. Never weaken exact rendering to remove a stage without font-output comparison. |
| `pkgs/handwriting-intake/README.md`, `default.nix`, selected receive/health/export/backup functions of `intake.py` | Content-addressed evidence and repeated integrity checks guard different provenance/race boundaries. SQLite already uses its native consistent backup API, with immutable evidence and exports verified under the declared lock. Actual readiness code targets Gufo and model routes; no stale health-route issue confirmed. Manual OCR is not a reason to run NAS inference or auto-load a model during this audit. |
| Selected queue/snapshot/event handling in `pkgs/handwriting-annotation/review.py` | Source task JSON plus append-only SQLite review events represent explicit domain behavior. No generic replacement demonstrated that removes this need. |
| `home/utility-storage.nix`, `pkgs/utility-storage/default.nix`, `lib/python/utility_storage.py` | Host-local private paths, atomic writes, 0600 config, 0700 intake and native systemd path units are sensible. Activation ordering is the bounded missing native relationship, described above. |

## Coverage limits and deferred items

- This was a targeted source pass, not an assertion that every line of the larger print/handwriting implementations was exhaustively proved. No font generation, printing, live model calls or active-unit tests were necessary for these findings.
- Media scanning, music acquisition, audio routing, call recording/checksum staging, Huion uploads and clipboard storage were covered in the earlier reports or other active lanes. Their deliberate failure-retention, HDD-spindown and disabled-Huion decisions were not reopened here.
- Native Herdr/Kitty/Nvim transport, editor recovery, terminal clipboard and Domicile switching remain with their assigned reviewers. Deeper NAS service changes remain deferred to issue 828.
- No production fix was made in this lane. Parent should decide whether the two small local/activation fixes join the current reviewable change or remain explicit next-update seams; the printer/manual-helper and font documentation items can be scheduled independently.
