**strix-coordinator on Linux 7.4-rc6 with its NPU (Tom, 2026-12-12, #865).** Tom:
"npu enablement can be realized by bumping on the strix halo (and only the
strix halo) to linux 7.4 rc6". strix-coordinator alone selects
`linuxPackages_testing` (7.4-rc6) from its own held input
`nixpkgs-kernel-coordinator`, pinned by revision like `nixpkgs-kernel`; the
NAS, the client and the dormant strix-worker stay on 7.3.4 from
`nixpkgs-kernel`. `myStrixCompute.npu.enable` (`modules/strix-npu.nix`,
coordinator only) replaces `amd_iommu=off` with `iommu=pt` and stops
blacklisting the in-tree `amdxdna`, which refuses to probe without an IOMMU
group. The nix-amd-ai NPU plane (its XRT, FastFlowLM), `flm` units and NPU
backend rows stay off; a user-space NPU runtime is separate work. Both changes
are boot-time state and are live only after a supervised reboot of
strix-coordinator; a build does not prove the NPU binds. This supersedes, for
strix-coordinator only, the single-Strix correction's "never an RC, and keep
the NPU disabled" and the 2026-08-29 decommission below; the ban on an
NPU-backed `utility` deployment stands.

**Call diarization bundle (Tom, 2026-12-10, expanded directive).** Tom authorized
one native Gufo `call-diarization` extension offering NVIDIA Nemotron 3.5
Transcribe and Microsoft VibeVoice-ASR for English calls, with whole-call
speaker activity, timestamps and transcription. He subsequently requested
feasible live streaming and other omitted capabilities too; qualify the
separate Streaming-7B checkpoint rather than claiming the offline checkpoint
accepts incremental audio. Only strix-coordinator opts into
`services.gufo-nemotron-speech.enable` and `useForCalls`; the module defaults
remain off and strix-worker remains dormant. The route
`nemotron-3.5-transcribe` uses the native NeMo-Speech.cpp SDK inside Gufo,
through the existing single-backend llama-swap supervisor. Deployment follows
successful packaged runtime/GPU qualification; a Nix declaration does not
prove activation or actual GPU execution. Preserve the client and publisher's
complete-output, source-hash and verified encoder/decoder GPU guards.
Keep anonymous native speakers, overlaps, aligned words and complete raw text;
do not infer participant names, rewrite lexical output or invent a join to a
separate diarizer. Keep both vendors' original output available for comparison;
disagreement is not evidence that an automatic selector knows the truth.
The existing VibeVoice-Streaming-7B loan remains available, and the pinned
Microsoft `VibeVoice-ASR-HF` original BF16 checkpoint is authorized for the
native implementation and qualification. Add production routes only after
their corresponding packaged quality and GPU gates pass. This
supersedes the historical one-diarizer, no-Gufo-diarization and non-streaming
VibeVoice retirement statements below. It changes no text, TTS, kernel, NPU,
timer or worker policy. See `docs/nemotron-call-transcription.md` for evidence
and qualification boundaries; measured diarization results have tradeoffs.

**Hy-Memory BF16 revival (Tom, 2026-12-04).** Tom explicitly revived the
original `tencent/Hy-Memory-30B-A3B` BF16 checkpoint for the native Gufo
community extension. Keep `hy-memory-30b-a3b-bf16` in the NAS Library and
strix-coordinator's wanted set. This is a BF16-only exception to the
Hy-Memory retirement below; the Q8 comparison artifact is not a permanent loan.
Qwen remains the production text model; this keep-set entry adds no route,
service, model load, activation or reboot. NPU work is separate.

**Model keep sets (Tom, 2026-11-25).** The NAS Library keeps Qwen3.8
Flash-Next GGUF and MiniMax H3, plus the originals of what strix-coordinator
borrows. strix-coordinator keeps Flash-Next, D3-Ultra, Qwen-Image, VibeVoice
ASR, the Qwen3 8B embedder, Qwen3-ASR and the two Qwen3-TTS builds (with the
TTS tokenizer and the K-2SO voice they need). Tom: "all the rest including
qwen38-27b are OUT." The Qwen3.8 27B rows (Q4, Q8, DFlash2, Heretic ARA), the
abliterated Flash-Next (SuperROC), Hy-Memory and GLM 5.3 left the catalog, so
`library-fetch` cannot bring them back; Gufo has no alternate. This replaces
the 27B, ARA, Hy-Memory and GLM lines below.

**One embedding route on Gufo (Tom, 2026-11-10).** Tom: "i m a gufo
maximalist." Embeddings are served by Gufo, not llama-server: Qwen3-Embedding-8B
Q8_0 (`qwen3-embedding-8b-q8-gguf`) is the route `qwen3-embedding-8b`
(`POST /v1/embeddings`) on the existing llama-swap endpoint on
strix-coordinator, run by Gufo v0.33.0 with the vendored community extension
compiled in (`modules/gufo-embedding.nix`, `pkgs/gufo-extensions/qwen3-embedding`,
flake input `gufo-embedding`). Tom: "embedder does not stay loaded besides
flash-next ; no situation where this will be the ase. ... ideally one embeding
endpoint through llama-swap". It is loaded on demand and swapped like every
other route: no group, no hook, no systemd unit, no PATH entry, never resident
beside Flash-Next. Only this route uses the v0.33.0 engine; every other route
keeps the `gufo` input until the fleet engine is re-qualified, and folding the
row into `modules/gufo-models.nix` is the follow-up then.

**Local DeepSeek retirement (Tom, 2026-11-08).** The local DS4 Q2,
vision and DSpark bundle is permanently retired: no catalog acquisition,
host wanted set or DS4 unit remains active. Physical Library deletion is
Tom's operation. Preserve unrelated remote/API DeepSeek provider routes.

**Single-Strix correction (Tom, 2026-11-08, #698).** The replacement
strix-worker is canceled and remains dormant. Donnerkeule/USB4 RDMA and
Gufo TP2 are disabled, their update watches are retired, and the unused
coordinator DS4 TCP rank is removed. Gufo uses its separate upstream
single-host input through llama-swap; do not switch it to the RDMA fork.
Flash-Next Q8 was TP2-only and leaves the catalog/wanted sets; 27B Q8,
Flash-Next Q4, ARA/uncensored single-host deployments, D3, speech and
Immich remain in scope. No deletion or blanket prune is part of activation.
Earlier dual-host target/qualification instructions below are historical.
The Donnerkeule repository and its former update mechanism are preserved
under ~/notes/references/technical/donnerkeule-retired-2026-11-08; do not
delete its GitHub repository on Tom's behalf. Kernel 7.4 is future work;
keep the chosen stable series, never an RC, and keep the NPU disabled
(superseded for strix-coordinator only on 2026-12-12: 7.4-rc6 and the NPU,
see the first paragraph).

**Kernel hold (Tom, 2026-12-08; coordinator exception 2026-12-12).** NixOS
release and kernel bumps wait while package leaves move. The NAS, the client
and strix-worker select their kernel from the flake input `nixpkgs-kernel`,
pinned by revision at Linux 7.3.4 (`hosts/client/default.nix`,
`modules/strix.nix`, `hosts/nas/kernel.nix`). strix-coordinator alone selects
Linux 7.4-rc6 (`linuxPackages_testing`) from `nixpkgs-kernel-coordinator`,
pinned by revision the same way (`hosts/strix-coordinator/default.nix`).
`nixpkgs-fresh` carries package leaves only and may be refreshed without
changing a kernel, initrd or module tree. Never add either kernel input to
`rollingInputOverrides`, and never point a kernel selection at another input.
Moving either is a kernel change: it needs Tom and a supervised reboot of the
hosts it serves. `checks.flake-lock` fails when the lock leaves a held
revision; `checks.fleet-connectivity` fails when a PC host's kernel is not its
input's kernel (7.3.4, or 7.4-rc6 for strix-coordinator). `ps4-dummy` is the
one host outside both: it sets `boot.kernel.enable = false` and boots its own
pinned PS4 kernel.

**Claude seats (2026-09-22; fleet target updated 2026-10-23).** Two Claude Code
logins belong on the NAS agent host: `cc` is `~/.claude` (the personal Claude Max login, config file
`~/.claude.json`), `cc2` is `~/.claude-work` (the leger.run Claude Max login,
config file `~/.claude-work/.claude.json`), selected only by `CLAUDE_CONFIG_DIR`
in the fish launchers (`home/dot_config/fish/config.fish`). Both share writable settings at
`~/.local/state/claude/settings.json`; no model or effort is pinned by Nix.
The initializer preserves existing choices and never resets them on activation; login, history, sessions and trust are per seat, so a
session id resumes only on the seat that created it (`claude-sessions` fans out
over the seats). `cc`, `cac`, `cc2` and `cac2` are plain shortcuts for
`claude --dangerously-skip-permissions` on their seat: they start in the current
directory and never call `journal-day` or cd into `~/today` (Tom, 2026-11-25).
Claude never saves workspace trust for `$HOME`, so a launch from `~` asks for
trust each time. No timer or generated brief is added.

**Agent skills (2026-12-08).** Dotfiles ships no agent skills. Tom: "remove the
skills from dotfiles - those will be managed externally moving fwd". No host
declares anything at or under `~/.claude/skills`, `~/.claude-work/skills`,
`~/.agents/skills` or `~/.codex/skills` (`tests/fleet-roles` checks every
host); a switch leaves whatever is there to that external manager. Code a
package or check needs stays here beside its user: the print renderer is in
`pkgs/paper-render/scripts/`. `/drain` is retired fully: its skill, engine and
engine tests are gone (Tom: "dnt do anything wrt "drain", that is retired
fully"), and so is its host configuration `home/ai-memory.nix` (Tom,
2026-12-08: "it is indeed a leftover , so we can remove it").
`~/today` carries no brief file (the stale brief was retired on 2026-10-13), and
there is no third seat (Tom, 2026-09-22: "no more cc3"), except a temporary
`ccr`/`cacr` on `~/.claude-rony` for Rony's echmoun.com migration (Tom,
2026-12-20): only the fish launchers, outside `seats`, `claude-sessions` and the
shared settings, removed when that work ends. Logins are hand
`/login`s, never a delivered secret (the old claude-credentials seed was removed
this day). `seats` reads its peer cache from `~/.local/state/tally-rewrite/meters`
(the directory name outlives Tally, which was removed on 2026-09-30).

**Google CLI accounts (Tom, 2026-11-10).** Antigravity replaces Gemini CLI
on NAS: Google retired consumer sign-in on Gemini CLI. `agy`, `agy2` and
`agy3` are Nix-delivered account launchers over llm-agents.antigravity-cli.
Each has a private data/token root, preserves HOME/cwd, uses the official
file-store fallback instead of one shared keyring entry, and applies the
NAS-only RDRAND mask. Tom authenticates with `agy[2|3] acp --login`. Models
and preferences remain mutable. API keys stay separate. The DSH full-agent
integration uses official `acp`; preserve the Gemini investigation as lineage.
See `docs/antigravity-cli.md` and `docs/gemini-cli.md`.

**Scheduled work (Tom, 2026-09-30; amended 2026-11-10).** No scheduled
agent work is declared in dotfiles. It is written as JSONC scheduled
items in an agency's `.agency/scheduled/` (the master agency is `~`) and
runs on the factory floor (`docs/scheduled.md`). The one exception is
the Scheduled heartbeat (D52). Tom, 2026-11-10: "one systemd timer
cnfigured in the dotfiels, the rest are not timers at all." The
heartbeat holds no schedule of its own: each hourly tick decodes the
cron times in those files, hands due work to the floor and wakes it.
The floor is the Agency plugin, installed into the core and not declared
here; the heartbeat wakes it through `agency-floor-nudge.service`, a
oneshot that runs `agency floor.nudge` (switch:
`services.scheduledHeartbeat.floorNudge`). The floor stays free of
clocks (Tom: "NO SCHEDULES EVER"). Substrate does not decide what is due (Tom,
2026-11-10: `re: "substrate decides what's due" NO.`). Silent-hours
releases (paper 06:05, speech 06:05) stay. Reactive triggers (a scan
lands in the paper inbox → process when there is bandwidth) are fine. A midnight
script that moves jsonl files to the NAS is out.

The one named exception is box upkeep, which is not agent work. These are the
only clocks dotfiles may declare (sweep 2026-09-30, D40–D51); anything else is a
hand-run service, a path/udev/session trigger, or a factory schedule:

| # | Unit(s) | Hosts | Declared in |
|---|---|---|---|
| D41 | failure-marker-reconcile | all | `modules/failure-surfacing.nix` |
| D42 | tripwire-coredump, tripwire-user-unit-failure (all); tripwire-nas-reachability, tripwire-disk-floor (2026-11-25, `hosts/strix-coordinator/disk-floor.nix`) (strix); tripwire-strix-reachability (client, #514); tripwire-disk-{root,boot,pool,immich,hdd}, tripwire-nas-mounts (NAS, O1 2026-11-10, `hosts/nas/storage-alerts.nix`) | all | `modules/tripwire.nix` |
| D43 | nix-gc (weekly), gc-root-reaper (daily) | all | `modules/gc-retention.nix`, `modules/gc-root-reaper.nix` |
| D45 | btrfs-scrub-mnt-nas (monthly); btrbk-nas off since 2026-10-28 | NAS | `hosts/nas/storage.nix`, `hosts/nas/snapshots.nix` (gate off) |
| D49 | fstrim, logrotate, fwupd-refresh, systemd-tmpfiles-clean (system and user) | all | NixOS defaults |
| D50 | smartd (`-n standby,q`; a daemon, not a timer) | NAS | `hosts/nas/storage.nix` |
| D52 | scheduled-heartbeat (hourly, OnStartupSec 2min, Persistent; Tom 2026-11-10) | NAS | `home/scheduled.nix` |

Besides these, the silent-hours releases are `paper-daemon-flush.timer` and the
06:05 entry of `speech-queue.timer` on NAS. Adding any other timer or
`OnCalendar` to this repository needs Tom. `tests/scheduled` fails on any NAS
user timer that is not in this list.

One reactive loop is not a clock: `wifi-ladder-return` on the client
(`hosts/client/wifi-ladder.nix`, Tom 2026-10-25) is started by the
NetworkManager dispatcher only when a fallback Wi-Fi rung comes up, and it exits
as soon as thomas-6ghz is back. Nothing starts it at boot or on a schedule; it
has no timer and no `OnCalendar` (tests/closet-topology asserts both).

**Updates (Tom, 2026-11-10 and 2026-11-12).** Fleet and CLI updates are
protocols of the master agency under `~/.agency/protocols/`, outside this
repository. This repository holds only the mechanism: the Scheduled heartbeat
and CLI, the hc core unit (`home/herdr-core.nix`) and the Agency core unit
(`home/agency.nix`). The nightly `update-check` program, its watch
list and its rolling `update/<input>` PRs are retired.

In any generated PR body or comment, imported release notes must stay in
collision-safe literal text fences, with only their release-page links
outside. Contributor mentions and upstream issue/PR references must never
become active GitHub Markdown in generated PR bodies or digest comments
(2026-10-22 notification incident). Truncate source text before fencing it,
never the rendered wrapper.

**Fleet target (Tom, 2026-10-22/23).** Rename strix to `strix-coordinator`;
`strix-worker` returns. Both are headless Ethernet compute hosts. The NAS is
the canonical home and agent host: hc terminals, history, credentials and harnesses.
`dsh` is the primary harness; pi was retired (2026-10-25). NAS retains routing, DNS,
Tailscale and the Library. The Zenbook client is the physical seat, with the Magic
Trackpad (the Huion tablet is disabled there since 2026-12-03: `myHuion.enable` is off); Domicile is the sole daily compositor. Sway, Niri, Vicinae, Mako and
external desktop menus are retired; use the native Domicile APIs. strix-coordinator
keeps its independent Tailscale fallback; use ordinary OpenSSH. Speech defaults to
client; synthesis stays on compute. These are cutover targets, not a claim
that the migration is live. Preserve live hc terminals. Reboot remains a
deliberate, supervised step. Activation of NAS and strix-coordinator, attended
or overnight, is decided by the master agency's fleet update protocol (see
Updates above), never by code in this repository; it activates only an idle,
inspected target and never reboots.

**Runtime isolation (2026-09-16 incident).** Tests and experiments that source
shell-script fragments, clean runtime directories, or launch test compositors
must run through `runtime-test -- <command> [args...]` (implemented in
`home/dot_local/bin/runtime-test`). It masks the live `/run/user` tree even if
the test hardcodes its path; it leaves checkout files writable. If bubblewrap
is unavailable, stop that test rather than silently running it on live sockets.
Never source script fragments selected by an unbounded text range: extract only
the intended function and inspect it first. A September 16 smoke test sourced
cleanup code along with a function and deleted the live user-service sockets.
Do not suppress unexpected coredumps or unit failures to make tests look healthy.

**Gufo replaces Halogen (Tom, 2026-10-13; updated 2026-10-23).** Tom: "i said let  move to
gufo!! not halogen!!!!" and "use that as the full collection of modles that we
use". The engine is the `rdma` branch of `github:neuhaus/gufo` (flake input
`gufo`, `modules/gufo.nix`), with dual-Strix inference in scope. Its existing
model collection is catalogued in
`lib/gufo-models.json` at the revisions Gufo's docs pin:
- Qwen3.8 Flash-Next (UD-Q4_K_XL GGUF with the MTP predictor and the vision
  projector): the default demand-loaded text model, served as `qwen3.8-flash-next` on
  `http://strix-coordinator:8731` (`llama-swap.service`, target endpoint);
- Qwen3.8-27B (UD-Q4_K_XL with the DFlash2 draft): retired 2026-11-25; it was the alternate on the same
  endpoint, selected by the API model ID or `gufo-switch <name>`. Gufo's DeepSeek V4 Flash 0731
  alternate was removed on 2026-10-25: DeepSeek is now kyuz0's V4.1 Flash
  1017 on ds4 (`modules/ds4.nix`), single host on strix-worker at
  `http://10.42.0.5:8732`, started by hand and reached through dsh;
- Qwen3-TTS 12Hz 1.7B Base, Qwen3-ASR 1.7B and Qwen-Image-2.1: on-demand
  loopback units with no boot target (ASR runs per job, never resident);
- MiniMax H3 FL2VA: licence accepted by Tom 2026-10-25, in the NAS Library. No
  strix wants it yet: it is 144 GB against 100 GB free on strix-coordinator and
  61 GB on strix-worker, and Gufo's video support is upstream work in progress.
Gufo answers 404 to a request naming any other model id, so callers send the
exact served id. Its text server has no `/v1/embeddings` (501); embeddings are
the separate on-demand route `qwen3-embedding-8b` on the same endpoint (never
resident beside Flash-Next). There is no reranking. Post-call diarization is
the separately pinned native NVIDIA route authorized on 2026-12-10 above.

**Halogen is fully retired (Tom, 2026-10-23).** Tom: "just read in previous output of yours also: halogen is OUT fullly as inference provider (moving to gufo-rdma) and as models (we use the gufo-specific ones)"
llama-swap owns port 8731 and starts Gufo on demand with one execution session, 102400 tokens of context,
thinking off and a fixed 1 GiB prefix cache. The provider, runtime, seat and
link labels are `gufo`; no retired-provider alias is supported. Callers use
Gufo's exact wire model IDs and the artifacts in `lib/gufo-models.json`.
The retired model rows are absent from the active catalog and wanted sets.
Their Strix leases were deleted with Tom's approval on 2026-10-23. Retained
NAS Library copies under `/mnt/nas/models/weights/halogen-*` are historical
bytes awaiting an explicit Library retirement, not active model definitions.
`docs/gufo-cutover.md` records the earlier coordinated provider changes
(historical: Substrate, whose catalog it migrated, is retired).
The RDMA engine/fleet-role rollout is separate from this declaration.

**Demand loading (Tom, 2026-11-01).** Follow Gufo maintainer Federico's
llama-swap pattern: standard NixOS service, upstream `mkGufoServe`, no preload,
ten-minute idle TTL for text/image and two minutes for Gufo audio. Model
selection in API requests swaps the backend; default upstream grouping keeps
one model loaded at a time. Add future models through
`services.gufo.models`, referencing catalog artifact IDs; the module derives
both llama-swap routes and the complete required loan set.
Routine probes use `/health`, `/running` and `/v1/models`, never `/upstream`,
which can wake a model. Direct Gufo units remain manual diagnostic paths and
conflict with the proxy; they have no boot target. See `docs/gufo-demand.md`.
Immich ML also runs on Strix; its socket starts it on demand with a 15-minute
idle shutdown.

**D3-Ultra (Tom, 2026-11-01).** D3 is a separate decision engine registered
with the same llama-swap supervisor as Gufo, not a Gufo model. The BF16
snapshot is pinned in `lib/decision-models.json`; acquire it on NAS and
explicitly borrow it to strix-coordinator. `services.d3-decision` runs the
native `vllm-srun` System One API under `/upstream/d3-ultra/v1/systemone`,
sharing the default single-backend group and idle unloading. Builds and
activation move no model bytes. See `docs/d3-decision-runtime.md` for the
selected native runtime and retained comparison evidence. Stock vLLM and
libstrix are retired experiments, not alternate deployment options. This gateway
scope covers D3 and Gufo; the existing qualified speech, one-off diarization and
Immich ML utilities remain separate (Tom, 2026-11-02).

**DSH plugins (Tom, 2026-11-01).** Nix pins plugin packages and
`programs.dsh.plugins` selects them by profile, following the existing nvim
package/list pattern. Runtime state stays writable outside the store.
`dsh mnemon` is the explicit Gufo-backed memory profile; normal profiles and
Claude/Codex gain no hooks. Mnemon setup/update commands are not the install
path. QMD was unused and is removed, with no ingestion or migration step.
See `docs/dsh-mnemon.md`.

**Free lanes in dsh (Tom, 2026-11-03).** API providers go through dsh; the
November 10 official Google CLI experiment is the separate exception above. Gemini's free tier is the
native pi-ai `google` route and the default (`google/gemini-3.8-flash`; three
AI Studio keys). OpenCode Zen's free models come through the known workaround
plugin jiesou/dsh-opencode-zen-free-provider, pinned in `pkgs/dsh-plugins`
and mounted only by the hand-run `dsh zen` profile, INSTEAD of installing the
OpenCode CLI (Tom: "it is a known workaround. let's use it"). The plugin
impersonates the OpenCode CLI toward opencode.ai; Zen's first-call 429 on a
plain client is a client-fingerprint gate. Four Zen keys and three Gemini
keys are agenix ciphertexts, one per account; `DSH_KEY_SLOT=<n>` picks one
per run and `DSH_ROUTE=<name>` picks the model (Tom: "it should be
straightforward to select the model that we use with each provider. no need
for round-robin style usage but it IS a nice to have"; round-robin is
deferred). The QwenCloud route was deleted with the account. Nothing
sensitive goes through a free lane; Gufo keeps that work. The stock
`headless` profile mounts no plugin. The second batch
(issue 687, same day) adds Groq, Mistral, Cohere, NVIDIA NIM, Cloudflare
Workers AI, Hugging Face, Cerebras and Vercel AI Gateway as `DSH_ROUTE`
picks on pi-ai's native catalog routes (Cohere hand-declared on its
OpenAI-compatible endpoint; Hugging Face is 402 until credits and Vercel has
a 0 balance, both the default of nothing; the stored Grok key has no
provider), with eighteen more brain-only ciphertexts selected by the same
`DSH_KEY_SLOT`; Gemini stays the
default and no lane has had a live call through dsh until the first commands
of `docs/free-lanes.md` section 5 are run. The plugin route did not pass
Zen's gate when measured after the switch (429 on every slot), so the
OpenCode CLI is installed as a headless client for that lane only, behind
the `zen` wrapper (Tom: "i m open to installing opencode just for the free
compute anyway"); nobody sits in `opencode`. See `docs/free-lanes.md`.

**The NPU path is decommissioned — permanently, 2026-08-29.** (Superseded in
part on 2026-12-12 by the first paragraph: strix-coordinator's NPU returns
through the in-tree driver with the IOMMU on; everything about FastFlowLM
below still holds, and strix-worker keeps `amd_iommu=off`.) FastFlowLM (`flm`)
is no longer installed on any host, and the XDNA2 NPU is not an inference target
on Strix. Strix boots with `amd_iommu=off`, which is by
itself enough to make the old NPU path unbootable; this is a decommission, not a
pause. Do not add a `flm` invocation, an `flm serve` unit, or an NPU backend row
back.

**The `utility` slot forwards to the local text model.** The stable ID
`utility` resolves to the compute host's demand-loaded Gufo Flash-Next model, and
the request-scoped `utility-model` wrapper forwards a single
chat-completions request to it over the wired LAN. `/print` dials that seam
under the same name and with the same CLI flags as before (`/drain` is
retired). What must
never come back is an NPU-backed utility deployment; the slot itself is live.

**Speech decision (2026-09-14, latest correction).** Use Qwen3-TTS 1.7B
Base Q8 through ServeurpersoCom/qwentts.cpp, with ONE K-2SO reference voice.
Tom rejected moving forward with CustomVoice, the character/personality project,
and multiple distilled or emotional voice profiles. Preserve completed research
as history; do not apply its personality instructions or build tone switching.
Use as much suitable material from across the supplied sub-three-minute montage
as remains reliable, rather than defaulting to the opening eight seconds.
Reference audio stays at its original speed. Validate longer generated readings
and preserve the liked baseline while testing a broader single reference. Tom
reported roughly seven to eight bangs in the expanded 86-second-bank demo and
wanted a cleaner midway. He subsequently accepted midway B after listening to
the complete 344-word reading and reported no bangs. B is now the active local
profile: a 44.02-second identity bank spanning six scenes and a 25.20-second
matched prefix with a quiet tail. The original favorite remains the comparison
baseline. Enrollment and fleet activation are separate; see the integration record below.
Word accuracy is insufficient: inspect repeated onset artifacts and listen to
quality feedback before treating a broader reference as an improvement.
TTS inference runs on the strix GPU; the ASUS Zenbook (`client`) only
plays the returned audio. Speech weights follow NAS Library/explicit borrowing.
`modules/qwen-tts.nix` owns on-demand synthesis, separate from the Gufo text server; it idles
out and has no boot target. Deterministic text chunks are stitched into one WAV.
The human is **Tom**; use his name naturally in assistant-written addresses,
without rewriting quoted documents or verbatim transcripts.
**Speech input is OUT (Tom, 2026-09-30):** the Alexa/openWakeWord wake listener
(`speech-wake`), Parakeet transcription, native Herdr hold-Space dictation and
the wake toggle were removed from every host, the Zenbook included. Do not
reintroduce a wake detector, a resident transcription service or a dictation
patch without Tom.

The strix's other model rows are task-specific. Qwen3-TTS 1.7B Base Q8
with the `qwen-k2so-midway-b` voice is the one TTS model (`modules/qwen-tts.nix`;
the voice has a second verified copy at
`/mnt/nas/documents/voice-references/qwen-k2so-midway-b/`, because it cannot be
re-downloaded). VibeVoice-ASR-Streaming-7B remains the legacy per-run
`call-diarize` comparison (Tom, 2026-09-16); the 2026-12-10 NVIDIA directive
above selects the coordinator's new post-call Gufo path after qualification.
The one embedder is `qwen3-embedding-8b-q8-gguf`
(`lib/embedding-models.json`), served on demand by the Gufo embedding route
`qwen3-embedding-8b` (`modules/gufo-embedding.nix`).

**Inference scope (Tom, 2026-10-23).** Dual-node inference on strix-coordinator
and strix-worker, GLM and Flash-Next Q4 and Q8 are allowed. This supersedes
their earlier bans; the neuhaus Gufo RDMA fork is the target engine.

Out, and not to be reintroduced: the flashnext / flashnix / vLLM-fork projects (flashnext-fp8 and
qwen38-flash-next-fp8 included), every Gemma model
(supergemma included), Ornith, Muse Glimmer, IBM Granite, the GGUF
Qwen3.6-35B-A3B and Qwen3.6-27B, Gemma 4 31B, every Qwen3-VL row (instruct, projectors and the VL
embedder), every FARA 1.5 model (4B, 9B, 27B) together with its browser agent,
the FLM NPU models, Flash-Next UD-IQ3_XXS and the ciru IU4 reference,
qwen3-coder-next, the sherpa-onnx keyword-spotting research model,
every VibeVoice except `vibevoice-asr-streaming-7b-bf16`, every Qwen TTS variant
except the production Base Q8 + tokenizer + K-2SO voice and Gufo's 1.7B BF16
Base (VoiceDesign, CustomVoice, the K-2SO CustomVoice experiments, khimaros,
0.6B), and
the uncensored candidates (Tom, 2026-09-11 and 2026-09-16; Gufo's collection,
2026-10-13, overrides the lines it conflicted with: DeepSeek, the GGUF
Qwen3.8-27B, Flash-Next as GGUF, the BF16 TTS Base). A new engine is a new
server module beside `modules/gufo.nix`, or it does not serve.

The weight plane lives outside Nix. `hosts/nas/models.nix`'s `library-fetch`
is the only thing that talks to Hugging Face; it fills the canonical NAS
Library and never deletes. A host's wanted set is declared in Nix and rendered
to `/etc/local-models/wanted.json`, but activation moves no bytes:
`sudo local-models-borrow --dry-run|--yes` copies and verifies wanted
artifacts from the Library into `/var/lib/local-models`, and
`sudo local-models-prune --dry-run|--yes` is the only thing that deletes a
loaned copy, and only when the set it computed has not changed underneath it.
`docs/nas/model-archive.md` is the retire/restore runbook; retired Library
bytes are listed in `/mnt/nas/models/weights/RETIRED-<date>.tsv`.

**Browser desktop retired (2026-10-31, #651).** The strix runs no Google Chrome,
shared browser desktop or `chrome-stream`; the client keeps Chrome. A flake
check asserts that no host declares a `browser-desktop` user service.

**Raw dotfiles come from `~/mecattaf/dotfiles`, not from the flake you switch
from (#313).** Every out-of-store link (`home/home.nix` `link`, herdr-core, nvim)
points into that checkout. Bring the branch there (ff-merge or `pull
--ff-only`) before `nixos-rebuild switch`, even when switching from a worktree.
`raw-dotfiles-guard` (`home/raw-dotfiles-guard.nix`) fails the Home Manager
activation, before any file is written, when a user unit's
`%h/.local/bin/<program>` is missing from that checkout. The client and both
strix hosts are the exception: `rawDotfiles.inStore` copies the same files into
the Nix store, so they have no checkout, no guard and no bootstrap clone. Only
the NAS keeps the checkout, and a deploy from the NAS is the update path for
the others. Do not clone the repo on them.


**Handwriting intake (2026-09-14).** `handwriting.internal` is the private
annotation menu, declared by `modules/handwriting-annotation.nix`: NAS DNS,
NAS Caddy and a CPU-only service on the NAS. Preserve `/var/lib/handwriting-annotation`
and its append-only writer/model-review history across updates. Model-assisted
resolutions are not writer labels. Huion sources arrive in `$(utility-path paper)/inbox`;
`$(utility-path paper)/intake` is the printing route. Use the demand-loaded Gufo Flash-Next model for serial
OCR with thinking explicitly off. `docs/handwriting-intake.md` records the
recipe, correction-evidence rules and real-Huion commissioning boundary. Do not
reseed live review state or treat stable legacy capture files as proof of device
page completeness.

**Speech integration (2026-09-14, input half removed 2026-09-30).** There is
no Gemma/router layer in the daily flow. Gemma and the non-streaming VibeVoice
ASR are retired (2026-09-16). No service startup downloads models. Use the NAS
manifests and explicit `local-models-borrow` transactions documented in
`docs/speech-operations.md`.

The `/speak` skill publishes visible Markdown files in `$(utility-path speech)/intake`;
the daemon synthesizes and plays through a seat during 06:00–24:00, matching
paper working hours, with a 06:05 release for anything held overnight.
Publishing a queue file is not evidence it was heard: consult playback receipts.

Keep `hc-core.service`'s `X-SwitchMethod=keep-old` protection: deployment must
not kill live PTYs. A moved herdr-core lands in a running core only through
`hc-restart-clean`, typed by a person outside any hc terminal.

The original montage, accepted midway B enrollment and evaluation outputs are
preserved on NAS; superseded speech model weights were deleted on 2026-09-16
(receipt in `/mnt/nas/models/weights/RETIRED-2026-09-16.tsv`). See
`docs/mykonos-overnight-integration.md` for the rollout/acceptance record, rather
than inferring activation from these declarations.

**Speech cleanup (2026-09-15).** Use functional speech names, never the idea’s
location as a product/service name. Hands-free follow-on conversation routing is
explicitly dropped. Keep supported implementation and tests in dotfiles; delete
superseded experimental code rather than archiving it on NAS. Keep listening
evidence and canonical model weights separately.
