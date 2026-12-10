# strix-coordinator NPU enablement for Gufo

Written 2026-12-10 on branch `npu/strix-xdna`, revised 2026-12-11 after the
second review. Tom approved the change on 2026-12-10; the switch and the
supervised reboot are his and wait until the REAX session has released the
GPU. **Nothing here is deployed.** No GPU or NPU compute was run to write it.
One exception to disclose: on 2026-12-10 at about 16:59, while the GPU lane
was closed, `llama-bench --help` was run on strix outside `runtime-test` and
without emptying `HIP_VISIBLE_DEVICES`, to read its flag names. llama.cpp loads its
backends before it parses arguments, and the HIP backend's registration
enumerates the devices, so that call most likely initialised the ROCm runtime
on the GPU for a moment. **[read in code]** (llama.cpp tag b9925,
`tools/llama-bench/llama-bench.cpp`, `ggml-cuda.cu`; not observed) No model
was loaded, no compute ran, and nothing persists. Read such flags from source,
or run the binary under `runtime-test` with `HIP_VISIBLE_DEVICES=` and
`ROCR_VISIBLE_DEVICES=` empty.

Evidence labels: **[read in code]** a source file says so; **[read on host]**
read-only inspection of strix-coordinator (sysfs, journal, store paths, no
device opened); **[evaluated]** a Nix evaluation of this branch; **[built]** a
Nix build; **[cpu-tested]** code run on the CPU in a check, against fakes,
no device; **[measured]** a value taken on the running host;
**[written]** a procedure step not yet run; **[declared]** a claim in
someone else's documentation or issue, not checked here; **[assumed]**
reasoning not yet checked; **[to measure]** waits for the reboot.

## 1. What the branch changes

| File | Change |
|---|---|
| `modules/strix-npu.nix` (new) | `myStrixCompute.npu.enable`: kernel parameter `iommu=pt`; a udev rule that keeps the NPU out of runtime suspend once `amdxdna` binds (`keepAwake`, default on); `strix-fabric-clock-hold.service` and the `strix-fabric-clock hold\|release\|status [sysfs root]` command, not started at boot (`fabricClockHold.atBoot`, default off); a hold that does not take within 30 s gives the clock back (`auto`), and the unit releases after a stop or a failed start (`ExecStopPost`) |
| `modules/strix.nix` | `amd_iommu=off` and the `amdxdna` blacklist only apply when the opt-in is off |
| `hosts/strix-coordinator/default.nix` | `myStrixCompute.npu.enable = true` |
| `flake.nix` (`checks.fleet-connectivity`) | The decommission asserts now pin the new state: `iommu=pt` on the coordinator, no `amd_iommu=off`/`on`, `amdxdna` not blacklisted, llama-swap with unlimited memlock and no `PrivateDevices`, `DevicePolicy` or `DeviceAllow`, the clock hold not boot-wanted, the nix-amd-ai NPU plane off on both hosts, and the worker unchanged |
| `flake.nix` (`checks.strix-fabric-clock`), `tests/strix-fabric-clock/test.sh` | The coordinator's exact clock command against a fake amdgpu sysfs tree: `status`, `hold`, `release`, a hold that never takes, no device; plus asserts on the unit's `ExecStart`/`ExecStopPost` |
| `AGENTS.md` | Dated paragraph "Gufo NPU enablement (Tom, 2026-12-10)"; the 2026-08-29 decommission and the 2026-11-08 single-Strix correction's "keep the NPU disabled" are marked superseded in part |
| `modules/strix-ai.nix`, `flake.nix` comments | XRT now comes from Gufo's package, not from nix-amd-ai |

What stays the same: the held kernel (7.3.4, `nixpkgs-kernel`), every
kernel package and input, the firmware set, Gufo and every route, llama-swap's
unit, strix-worker (it keeps `amd_iommu=off` and the blacklist). No route
passes `--npu`, so no existing model moves to the NPU.

## 2. Evidence

### The IOMMU must be on

- First requirement, at probe: `aie2_init` (Linux 7.3.4,
  `drivers/accel/amdxdna/aie2_pci.c`) fails with "Running without IOMMU not
  supported" when the device has no IOMMU group (`xdna->group`, taken in
  `amdxdna_iommu_init`). With `amd_iommu=off` the driver does not bind and no
  `/dev/accel` node exists. **[read in code]**
- Second requirement, at open: `amdxdna_drm_open`
  (`drivers/accel/amdxdna/amdxdna_pci_drv.c`) binds the opening process with
  `iommu_sva_bind_device` and gets a PASID. If that fails and no debugfs
  carveout is configured, the open fails with `-EINVAL` ("PASID unavailable
  and carveout not configured"). The only other mode, `force_iova`, also needs
  an IOMMU group. So Gufo's `npu::Device::Open` cannot succeed with the IOMMU
  off. **[read in code]**
- The firmware exposes the IOMMU: the host has an ACPI IVRS table
  (`/sys/firmware/acpi/tables/IVRS`). **[read on host]**
- The AMD IOMMU driver gives PASID-capable PCI devices an identity domain by
  default when memory encryption and SNP are off
  (`amd_iommu_def_domain_type`, `drivers/iommu/amd/iommu.c`), and sets up the
  PASID table for them in passthrough mode (`init_gcr3_table`). The GPU and
  the NPU are such devices. **[read in code]** SME is not active on this host
  (no `sme` CPU flag, no "Memory Encryption Features active" line in the boot
  log). **[read on host]**
- `iommu=pt` sets the default domain of every other device to identity too
  (`arch/x86/kernel/pci-dma.c`; kernel-parameters.txt "Use passthrough mode by
  default"), so NVMe and NIC DMA stay untranslated as they were with the
  IOMMU off. Untrusted (external-facing) devices still get a DMA domain.
  **[read in code]**
- amdgpu treats an identity domain as direct-mapped RAM
  (`amdgpu_device_check_iommu_direct_map`), the same as no IOMMU.
  **[read in code]**
- `amd_iommu=on` is no option of this kernel: `parse_amd_iommu_options`
  knows `off`, `force_enable`, `force_isolation`, `pgtbl_v1/v2`,
  `irtcachedis`, `nohugepages`, `v2_pgsizes_only`, `fullflush`, and prints
  "Unknown option" for anything else. **[read in code]** (The 2026-07 NPU
  setup also pinned `iommu.passthrough=0`, translated mode; commit 1c585f8e.)
- Halogen's NPU docs: "`amd_iommu=off` ... turns the NPU off. `iommu=pt` keeps
  it." A TheRock#8709 reporter runs `iommu=pt` with the in-tree driver.
  **[declared]**

### Driver, firmware, device node

- `amdxdna.ko` is in the running 7.3.4 module tree; the NPU is
  `0000:c3:00.1`, `1022:17f0` revision `0x11`, with no driver bound today.
  **[read on host]**
- Revision `0x11` selects `npu5` with firmware path `amdnpu/17f0_11/`, and the
  driver tries `npu_7.sbin` before `npu.sbin` (`amdxdna_pci_drv.c`,
  `npu5_regs.c`, `aie2_pci.c`). **[read in code]** The host already carries
  `amdnpu/17f0_11/npu_7.sbin -> npu.sbin.1.1.2.65` from
  `linux-firmware-20260622` (Gufo asks for 20260110 or newer).
  **[read on host]** **[evaluated]**
- An unblacklisted in-tree `amdxdna` loads at boot by its PCI alias: it did so
  on the worker's first 7.2 boot (commit e1bd623e's message). No
  `boot.kernelModules` entry is added, so a live switch should not load it
  into a kernel that still has the IOMMU off. **[assumed]** (udev loads
  modules on `add` events only)
- systemd 261's `50-udev-default.rules` makes accel nodes `GROUP="render",
  MODE="0666"`; llama-swap's dynamic user is in render and video, and its unit
  has no `PrivateDevices` or device policy. **[read on host]** **[evaluated]**

### The runtime: Gufo's own XRT

- Gufo v0.41.0's package links XRT 2.26 (`Xilinx/XRT@06c43a7f`) with the
  amdxdna plugin (`amd/xdna-driver@010b7d2f`) through the RUNPATH of
  `lib/gufo/libgufo_npu_xrt.so` (`.devops/nix/xrt`, `package.nix`
  `postFixup`), and the release output keeps it. **[read in code]** The
  deployed `/nix/store/5gqb652k…-gufo-0.41.0` has `lib/gufo/libgufo_npu_xrt.so`
  and `share/gufo/npu/{bfpgemm,q8gemm,qwen3dec,qwen3pre}`. **[read on host]**
- At that XRT revision `XILINX_XRT` is ignored on Linux; the root is found
  from `libxrt_coreutil` (`module_loader.cpp`). **[read in code]** So a
  second XRT in the system profile would buy nothing for Gufo; none is added.
- Gufo patches the plugin to map the 64 MiB device heap with `MAP_POPULATE`
  instead of `MAP_LOCKED` (`.devops/nix/xrt/default.nix`). Gufo's pinned
  GPU-visible host buffers still count against `RLIMIT_MEMLOCK`
  (`docs/internal/state-memory.md`); llama-swap already runs with
  `LimitMEMLOCK=infinity`. **[read in code]** **[read on host]**
- The NPU is opt-in per model: the in-tree providers open it only for
  `--npu` (`src/models/qwen3_asr/provider.cpp`, `qwen3_tts/provider.cpp`,
  `embedding_gemma2/provider.cpp`). **[read in code]**
- `amdxdna` suspends the NPU after 5 s idle (`AMDXDNA_AUTOSUSPEND_DELAY`,
  `pm_runtime_allow`). **[read in code]** Gufo measured about 110 ms more on
  the next request and recommends `power/control=on` for `--npu`
  (`docs/install.md`). **[declared]** The udev rule sets it at every bind.

### GPU and NPU at once

- ROCm/TheRock#8709 (open): with a ROCm engine on the GPU and NPU work at the
  same time, the Data Fabric logs deferred MC28 errors within seconds and the
  host later hangs until power-cycled; holding FCLK at its top level in
  `manual` mode (other clocks free) gave 0 errors in a 30-minute soak. AMD
  says PMFW 100.8.0 and later fixes the original fault; a later report on
  PMFW 100.16.0 still hangs without the hold and is clean with it; another
  owner hangs even with it held. amd/xdna-driver#1605 (closed) shows NPU
  command timeouts beside llama.cpp on ROCm. Gufo's `docs/install.md` warns of
  the same. **[declared]**
- This host: BIOS 03.06 (2026-07-13, INSYDE), PMFW `smu fw version =
  0x0a640800 (100.8.0)`, `pp_dpm_fclk` levels 400 to 2000 MHz.
  **[read on host]**
- amdgpu ignores workload power-profile requests while the DPM level is
  `manual` (`smu_switch_power_profile`). **[read in code]** This APU exposes
  no `pp_power_profile_mode`, so holding the clock probably costs no compute
  profile here. **[read on host]** **[assumed]** The benchmark measures it.
- So the hold exists as a unit but is hand-started: only GPU+NPU runs need
  it, and its GPU cost is part of the benchmark below.
- Credit: the mechanism is the one in ROCm/TheRock#8709. Halogen's
  `deploy/host/halogen-fabric-clock` and its unit (halogen-flash-server
  `cb44c51`, all rights reserved) were consulted and not copied.

### What enabling may cost the GPU

Halogen credits `amd_iommu=off` with 13-16% more GPU prefill. **[declared]**
No measurement of `iommu=pt` on the GPU was found. The GPU has an identity
domain either way (above), so the remaining differences are interrupt
remapping and the IOMMU's presence in the path. **[assumed]** That reasoning
does not make the cost small. By the same kernel code
(`amd_iommu_def_domain_type`), the GPU is identity-mapped on any boot with the
IOMMU on, with or without `iommu=pt`. So if Halogen's 13-16% was measured
against a stock IOMMU-on boot, `iommu=pt` recovers none of it. **[assumed]**
(Halogen's baseline is not stated in the sources read here.)

**Plan for the full 13-16% prefill loss until arm B of section 5 measures
this host.** Tom fixes the loss he accepts before the reboot (section 4.0).
The benchmark decides. Nothing here claims a number.

## 3. What was checked on this branch

- `nixosConfigurations.strix-coordinator`: kernel parameters
  `amd_pstate=active iommu=pt amdgpu.gttsize=126976 ttm.pages_limit=33554432
  watchdog.stop_on_reboot=0 …`, blacklist `[ mt7925e ]`, the hold unit with
  `wantedBy = [ ]`, llama-swap `LimitMEMLOCK=infinity`,
  `hardware.amd-npu.enable = false`. **[evaluated]**
- The other hosts, with `tests/fleet-roles/compare.nix` against `origin/main`
  (`3fbd619f`), which pins the revision stamp (NAS, 2026-12-10, commit
  `6afc46aa`): the `strix-worker`, `nas` and `ps4-dummy` toplevel derivations
  are equal. `client` needs import-from-derivation for that comparison;
  evaluated with it allowed and building disabled (the source it imports is
  already in the store), its toplevel differs only in
  `dsh-domicile-client-payload`, which embeds the whole flake source (the one
  input `compare.nix` does not pin). `strix-worker` keeps `amd_iommu=off` and
  the `amdxdna` blacklist. **[evaluated]**
- The coordinator's toplevel differs from `origin/main` in `boot.json` (the
  command line), the initrd and `etc/modprobe.d/nixos.conf` (the blacklist),
  the extra udev rules, the new unit and command, and `nixos-version`; the
  kernel derivation is the held one. **[evaluated]**
- All 70 `checks.x86_64-linux` derivations evaluate (NAS, 2026-12-10,
  commit `b398e5e9`). **[evaluated]**
- On strix, from a clone of commit 8c83d133, after the disk and memory checks:
  the coordinator toplevel
  `/nix/store/pl8l4zch…-nixos-system-strix-coordinator-26.11.20260723.e2587ca`
  and `checks.fleet-connectivity`, `deadnix`, `nixos-only` built (39 small
  derivations, nothing compiled; `writeShellApplication` ran shellcheck on
  the clock script). **[built]** Its `kernel-params` read `amd_pstate=active
  iommu=pt amdgpu.gttsize=126976 …`, its kernel is the running bzImage
  (`linux-7.3.4`, same store path), `etc/modprobe.d/nixos.conf` blacklists
  only `mt7925e`, and `nix store diff-closures /run/current-system` lists
  only `strix-fabric-clock` and its unit as added. **[read on host]**
- `strix-fabric-clock status` (read-only) finds `0000:c2:00.0`, reads
  `auto`, and the level parser picks level 7 (2000 MHz). The clock moved
  between 2000 and 1600 MHz on two reads under `auto` that afternoon.
  **[read on host]** `hold` and `release` write sysfs and were not run on
  the GPU.
- Review fixes, rebuilt on strix from commit `b398e5e9` (df 222 GB free,
  MemAvailable over 50 GiB, `build.lock`, a `MemoryMax=12G` scope): the
  coordinator toplevel
  `/nix/store/3ialh8qg…-nixos-system-strix-coordinator-26.11.20260723.e2587ca`
  (kernel parameters `… iommu=pt …`, the running bzImage, `diff-closures`
  against the running system adds only `strix-fabric-clock` and its unit) and
  `checks.fleet-connectivity`, `strix-fabric-clock`, `deadnix`, `nixos-only`
  built; `nixfmt --check` passes on the changed Nix files. **[built]**
  `checks.strix-fabric-clock` ran the coordinator's exact command in the
  build sandbox against a fake sysfs tree whose fake kernel prints levels the
  way `smu_v14_0_0_emit_clk_levels` does: `status` changes nothing, `hold`
  sets `manual` and marks level 7, `release` sets `auto`, a hold whose level
  never takes exits 1 after 30 s with the mode back at `auto`, and a tree
  with no device exits 1. **[cpu-tested]** The fake tree is not the GPU:
  `hold` and `release` on the real `pp_dpm_fclk` stay [to measure] in the
  window (section 4.6).
- Second-review fixes, 2026-12-11: this document only; no Nix file changed,
  so the evaluations and builds above stand for the Nix side. The branch is
  9 commits behind `origin/main` (`90463298`); bringing it up to `main` is
  the first window step (section 4.0), not done here.

## 4. The supervised reboot (Tom)

Run from NAS as tom unless a step says strix. Keep the stages apart: built,
staged, rebooted, verified.

### 4.0 Preconditions

1. **Tom's explicit go.** The REAX session has released the GPU, as Tom
   knows it, and Tom says the window may start. No marker file is the
   signal: `/var/tmp/gufo-unlimited-svg/` and its `GPU-CLOSED` file were gone
   from strix by 2026-12-10 22:30 **[read on host]**, so their absence says
   nothing about the GPU. Which lock file, if any, this lane takes is Tom's
   open decision; this procedure takes none, and never takes another
   session's lock. Then a positive check, taken while llama-swap still runs
   (section 5 stops it):

   ```sh
   ssh strix-coordinator 'for p in $(sudo find /proc/[0-9]*/fd -lname /dev/kfd 2>/dev/null | cut -d/ -f3 | sort -u); do
     ps -o pid=,unit=,comm= -p "$p"; done'
   ```

   Every line must name `llama-swap.service` (no line at all is fine). Any
   other holder is a stop: the GPU is not free.
2. **Tom has fixed the GPU prefill loss he accepts** for `iommu=pt` (section
   2, "What enabling may cost the GPU"). Plan for the full 13-16% until arm B
   measures it.
3. **Bring the branch up to `main`, then set `REV`.** On NAS, in a checkout of
   the branch (the worktree `/tmp/gufoext-parity/wt/dotfiles-npu` while it
   exists, else a new worktree under `/tmp` from `origin/npu/strix-xdna`):

   ```sh
   git fetch origin
   git merge --no-edit origin/main                   # stop on a conflict
   BASE=$(git rev-parse origin/main); CAND=$(git rev-parse HEAD)
   for host in strix-coordinator strix-worker nas ps4-dummy; do
     printf '%s: ' "$host"
     nix eval --impure --json --option allow-import-from-derivation false --expr "
       (import ./tests/fleet-roles/compare.nix {
         base = \"git+file://$PWD?rev=$BASE\";
         candidate = \"git+file://$PWD?rev=$CAND\";
       }).\"$host\".equal"
   done
   gh api user --jq .login                           # must print mecattaf, else stop
   git push origin HEAD:npu/strix-xdna
   REV=$(git ls-remote https://github.com/mecattaf/dotfiles refs/heads/npu/strix-xdna | cut -f1)
   test "$REV" = "$CAND" && echo pushed
   ```

   Expected: `strix-coordinator: false`, and `true` for the other three.
   `client` is left out: it needs import-from-derivation, and its toplevel
   always differs, because `dsh-domicile-client-payload` embeds the whole
   flake source, which `compare.nix` does not pin (section 3). Whether the
   coordinator differs only in the intended items is checked after the build
   (section 4.1). Each host's evaluation took about a minute on NAS
   (strix-worker, 2026-12-11). **[evaluated]** A build of a stale branch
   would boot the host without `main`'s later changes, and arms A and B could
   then differ by more than the IOMMU.
4. **`main` and the branch.** The fleet update (the master agency's protocol)
   switches strix-coordinator to `main` and never reboots it.
   - **Before the window the branch must not reach `main`.** The next fleet
     switch would make `iommu=pt` the boot default, and the next boot of any
     kind (power cut, watchdog reset) would take it unsupervised, with no arm
     A and no one-shot fallback.
   - **After a window you keep, the branch must reach `main` promptly**, by a
     merge commit (not squash or rebase), so that `REV` becomes an ancestor
     of `main`. Until then the fleet update's G-drift gate skips
     strix-coordinator on every run: it defers a host whose running
     `configurationRevision` is not an ancestor of `origin/main`
     (`~/.agency/protocols/fleet-update/steps/scan.py`). **[read in code]**
     And any switch from a `main` without the branch, by hand or otherwise,
     stages `amd_iommu=off` again for the next boot and removes the udev rule
     and the clock unit from the running system (the running kernel keeps
     its IOMMU setting until a reboot).
   - Until the reboot of section 4.4 the host runs a `main` revision, so a
     fleet run in that time would pass the gate, switch it and add a
     generation. Hold the window when no fleet run is due; the `same` check
     of section 4.3 stops the staging if one switched the host anyway.

### 4.1 Build on strix

```sh
ssh strix-coordinator df -h /nix                  # stop below 25 GB free
ssh strix-coordinator "rm -rf /var/tmp/npu-enable/dotfiles && \
  git clone --quiet https://github.com/mecattaf/dotfiles /var/tmp/npu-enable/dotfiles && \
  git -C /var/tmp/npu-enable/dotfiles checkout --quiet $REV"
ssh strix-coordinator "cd /var/tmp/npu-enable/dotfiles && nix build \
  .#nixosConfigurations.strix-coordinator.config.system.build.toplevel \
  .#checks.x86_64-linux.fleet-connectivity \
  --out-link /var/tmp/npu-enable/out/strix-coordinator"
```

`/var/tmp` survives the reboot on this host (`hosts/strix-coordinator/impermanence.nix`);
the out-link is the GC root until the system profile holds the closure.

Then check what the new generation changes against the one that runs:

```sh
ssh strix-coordinator nix store diff-closures /run/current-system /var/tmp/npu-enable/out/strix-coordinator
```

On 2026-12-10 it listed only `strix-fabric-clock` and its unit as added
**[read on host]**; the kernel parameters, the blacklist and the udev rule
changed too but did not appear in it. Anything more came from
`main` since the running generation was deployed. A change to Gufo,
llama.cpp, ROCm, Mesa or the firmware would make arms A and B differ by more
than the IOMMU: then either let the fleet update bring the host to `main`
first and build again, or record that the arms are confounded.

### 4.2 Control reboot, then benchmark arm A (before, current generation)

On 2026-12-10 the host had been up since 2026-11-25 on generation 20, while
generation 23 was running (`/run/booted-system` and `/run/current-system`
differ; same kernel, initrd and kernel parameters). **[read on host]** One
plain supervised reboot on the current generation first does three things:
arm A runs on a fresh boot like arms B and C (section 5), the booted entry
becomes the running generation, and the headless reboot path is proven before
anything changes.

```sh
ssh strix-coordinator 'test "$(readlink -f /run/current-system)" = "$(readlink -f /nix/var/nix/profiles/system)" && echo same'
ssh strix-coordinator "sudo bootctl status | grep -E 'Default Entry|OneShot Entry'"   # expect nothing
ssh strix-coordinator sudo systemctl reboot
# after it answers:
ssh strix-coordinator 'readlink -f /run/booted-system /run/current-system; cat /proc/cmdline'
```

The two paths must be equal and the command line must still hold
`amd_iommu=off`. Then run section 5 with `ARM=A`. Keep the results:
`/var/tmp/npu-enable-bench/A/`.

Skipping the control reboot leaves section 4.3 correct (it finds the
fallback entry from the running generation, not from the boot), but arm A
then runs on a long-running system: if arm B falls outside A's spread, run
arm A' before reading it as an IOMMU cost (section 5). Without the control
reboot the fallback generation has never been booted: it has the booted
kernel, initrd and kernel parameters **[read on host]**, but its userspace is
unproven at boot.

### 4.3 Stage the new generation, boot it once

The fallback is the generation running now, found by its toplevel. Not
`bootctl set-default @current`: that copies the entry the host booted from
(`LoaderEntrySelected`), which can be an older generation than the one
running, and the boot menu keeps only the newest three profile generations
(`boot.loader.systemd-boot.configurationLimit = 3` **[evaluated]**; the
nixpkgs boot builder removes every other `nixos-*.conf` **[read in code]**).
After staging, an entry from before the last three generations is gone, and
systemd-boot then falls back from the unmatched EFI default to
`loader.conf`'s default, the new generation. **[read in code]** (Found in
review, 2026-12-10: the host was booted from generation 20 with 23 running.)

On strix, as tom. First record the running generation and check it. This
block changes nothing on the host:

```sh
TOP=$(readlink -f /var/tmp/npu-enable/out/strix-coordinator)
RUN=$(readlink -f /run/current-system)
OLDGEN=$(readlink /nix/var/nix/profiles/system); OLDGEN=${OLDGEN#system-}; OLDGEN=${OLDGEN%-link}
test "$RUN" = "$(readlink -f /nix/var/nix/profiles/system)" && echo same   # else stop
rollback-offline --list | tail -n 3                # $OLDGEN is marked (current)
sudo bootctl status | grep -E 'Default Entry|OneShot Entry'   # expect nothing yet
printf '%s=%q\n' REV "$(git -C /var/tmp/npu-enable/dotfiles rev-parse HEAD)" \
  TOP "$TOP" RUN "$RUN" OLDGEN "$OLDGEN" > /var/tmp/npu-enable/window.env
cat /var/tmp/npu-enable/window.env
```

Go on only if `same` printed, `$OLDGEN` is the generation marked `(current)`,
`bootctl` printed nothing and `REV` is the commit of section 4.0. Otherwise
stop here; nothing has changed. Shell variables do not survive the reboots,
so `/var/tmp/npu-enable/window.env` keeps them (`/var/tmp` survives a reboot
on this host): in every later SSH session on strix, start with
`. /var/tmp/npu-enable/window.env`. `RUN` names the running toplevel
everywhere in this document.

Then stage the new generation and set the one-boot entries. `/boot` is
readable by root only, so the entry lookup expands its glob as root:

```sh
sudo nix-env -p /nix/var/nix/profiles/system --set "$TOP"
sudo "$TOP/bin/switch-to-configuration" boot
one_entry() {   # the ID of the one boot entry that starts toplevel $1
  local f
  f=$(sudo sh -c 'grep -lF "init=$1/init" /boot/loader/entries/*.conf' sh "$1") || return 1
  [ -n "$f" ] && [ "$(printf '%s\n' "$f" | wc -l)" = 1 ] || return 1
  basename "$f"
}
if OLD=$(one_entry "$RUN") && NEW=$(one_entry "$TOP") && [ "$OLD" != "$NEW" ]; then
  echo "old=$OLD new=$NEW"
  sudo bootctl set-default "$OLD"   # any later boot: the generation running now
  sudo bootctl set-oneshot "$NEW"   # the next boot only: the new one
  printf '%s=%q\n' OLD "$OLD" NEW "$NEW" >> /var/tmp/npu-enable/window.env
else
  echo "STOP: no single boot entry for the running or the new generation"
fi
sudo bootctl status | grep -E 'Current Entry|Default Entry|OneShot Entry'
sudo bootctl list | awk '$1 == "id:" { print $2 }' | grep -Fx -e "$OLD" -e "$NEW"
```

Go on only if all of these hold:

- the lookup printed `old=… new=…`, not `STOP`;
- `bootctl status` prints `Default Entry: $OLD` and `OneShot Entry: $NEW`
  (systemd 261 prints both lines when the EFI variables are set);
- the last command prints both IDs: both entries are on the ESP.

The EFI default overrides the `default` that `switch-to-configuration boot`
wrote to `loader.conf` (`man loader.conf`). `boot` changes nothing the
running system uses. If two entries start the running toplevel (the same
system staged twice), the lookup stops; either one boots the same system, so
set `OLD` by hand to one of them, append `OLD` and `NEW` to `window.env` with
the `printf` line above, and go on.

**Stop path: unstage before leaving.** If any check above fails, do not
reboot, and do not leave the new generation staged. `nix-env --set` and
`switch-to-configuration boot` have already made it the `loader.conf`
default (nixpkgs `systemd-boot-builder.py`, `write_loader_conf`)
**[read in code]**, and the one-shot variable may point at it, so a later
power cut or watchdog reset would boot it unsupervised, and with the EFI
variables cleared, with no fallback set. Put the running generation back
first, then clear both EFI variables:

```sh
. /var/tmp/npu-enable/window.env                   # in a new session
test -x "$RUN/bin/switch-to-configuration" && echo run-ok   # else stop: RUN is not set
sudo nix-env -p /nix/var/nix/profiles/system --set "$RUN"
sudo "$RUN/bin/switch-to-configuration" boot
sudo bootctl set-default ""
sudo bootctl set-oneshot ""
sudo bootctl status | grep -E 'Default Entry|OneShot Entry'   # expect nothing
test "$(readlink -f /nix/var/nix/profiles/system)" = "$RUN" && echo unstaged
sudo bootctl list | grep -A8 '(default)' | grep -qF "init=$RUN/init" && echo default-is-run
```

`run-ok`, `unstaged` and `default-is-run` must all print. `--set "$RUN"`
adds a profile generation (it starts the same toplevel as `$OLDGEN`). Any
added generation changes what `nix-env --rollback` ("the previous
generation") means, which is why section 4.7 rolls back by number. The built
closure stays in the store under its out-link for the next attempt.

The one-shot is the safety net: the host is headless, and if the new boot
panics (`panic=30`), hangs under the armed watchdog (`sp5100_tco`, 2 min,
`watchdog.stop_on_reboot=0`) or is power-cycled, systemd-boot starts `$OLD`,
the generation that was running before the window. It has the same kernel,
initrd and kernel parameters as the boot it replaces. **[read on host]** If
the control reboot of section 4.2 was skipped, its userspace has never been
booted.

### 4.4 Reboot

```sh
ssh strix-coordinator sudo systemctl reboot
```

Wait for SSH (Gufo models load on demand, so nothing big starts at boot). If
the host does not answer within 10 minutes, power-cycle it: it comes back on
`$OLD`, the generation that was running before the window.

### 4.5 Verify (strix)

```sh
. /var/tmp/npu-enable/window.env                   # TOP, RUN, OLDGEN, OLD, NEW, REV
test "$(readlink -f /run/booted-system)" = "$TOP" && echo booted-new
cat /proc/cmdline                                  # iommu=pt, no amd_iommu=off
journalctl -k -b --no-pager | grep -E 'iommu: Default domain|AMD-Vi|amdxdna|Previous system reset'
#   iommu: Default domain type: Passthrough (set via kernel command line)
#   amdxdna 0000:c3:00.1: ... Load firmware amdnpu/17f0_11/npu_7.sbin, no *ERROR* line
cat /sys/bus/pci/devices/0000:c2:00.0/iommu_group/type   # identity (GPU)
cat /sys/bus/pci/devices/0000:c3:00.1/iommu_group/type   # identity (NPU)
ls -l /dev/accel/accel0                            # crw-rw-rw- root render
cat /sys/bus/pci/devices/0000:c3:00.1/power/control      # on
cat /sys/bus/pci/devices/0000:c2:00.0/mem_info_gtt_total # unchanged from before
strix-fabric-clock status                          # auto (not held)
systemctl --failed
sudo systemd-run --wait --pipe --collect -p User=tom -p LimitMEMLOCK=infinity \
  /run/current-system/sw/bin/gufo diagnose --section npu
sudo systemd-run --wait --pipe --collect -p User=tom -p LimitMEMLOCK=infinity \
  /run/current-system/sw/bin/gufo diagnose --section gpu
```

`gufo diagnose --section npu` reports the accel node, driver, firmware and
whether XRT opens the device; that is the NPU smoke for this window
(`ProbeDevices()`). Any `amdxdna` error, a missing node or a failed open is a
stop: take the rollback. If `booted-new` did not print, the host came back
on `$OLD` (the new boot failed, or the host was power-cycled): that is a stop
too. Take the rollback of section 4.7 so the new generation is no longer the
`loader.conf` default; its reboot is then optional, because `$OLD` already
runs.

The smoke above runs as tom in a plain unit. llama-swap, which will start the
NPU routes, runs sandboxed, so run the same command a second time with
llama-swap's sandbox settings that bear on device access. They are taken from
`nix eval --json .#nixosConfigurations.strix-coordinator.config.systemd.services.llama-swap.serviceConfig`
on this branch (2026-12-10) **[evaluated]**; take them again if
`modules/gufo.nix` changed. Left out: the Exec, restart and timeout settings,
the memory limits, and `CacheDirectory=llama-swap` (a transient dynamic user
would take over llama-swap's cache directory).

```sh
SANDBOX=(
  -p DynamicUser=yes -p SupplementaryGroups=render -p SupplementaryGroups=video
  -p PrivateDevices=no -p PrivateUsers=yes -p PrivateTmp=yes -p PrivateMounts=yes
  -p ProtectSystem=strict -p ProtectHome=yes -p ProtectProc=invisible
  -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectKernelLogs=yes
  -p ProtectControlGroups=yes -p ProtectClock=yes -p ProtectHostname=yes
  -p RestrictNamespaces=yes -p RestrictRealtime=yes -p RestrictSUIDSGID=yes
  -p "RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX"
  -p LockPersonality=yes -p NoNewPrivileges=yes -p MemoryDenyWriteExecute=no
  -p RemoveIPC=yes -p CapabilityBoundingSet=
  -p SystemCallArchitectures=native -p SystemCallErrorNumber=EPERM
  -p SystemCallFilter=@system-service -p SystemCallFilter=~@privileged
  -p ReadOnlyPaths=/var/lib/local-models -p WorkingDirectory=/tmp
  -p LimitMEMLOCK=infinity
)
sudo systemd-run --wait --pipe --collect "${SANDBOX[@]}" \
  /run/current-system/sw/bin/gufo diagnose --section npu
```

It must report the same device and a successful open as the first smoke. A
failure only here is a sandbox finding, not an NPU fault: record it and
keep the window going (no route uses the NPU yet), but fix the unit before
any `--npu` route is added.

### 4.6 Benchmark arms B and C (after)

Run section 5 with `ARM=B` (clock free). Then hold the clock and run
`ARM=C`:

```sh
sudo systemctl start strix-fabric-clock-hold.service
strix-fabric-clock status                          # manual, '*' on the top level
# ARM=C run
sudo systemctl stop strix-fabric-clock-hold.service   # back to auto
```

If the start fails, the level did not take within 30 s and the clock is
already back at `auto` (the script and the unit's `ExecStopPost` both give
it back): record that, skip arm C, and leave `fabricClockHold.atBoot` off.

### 4.7 Keep, or roll back

Keep (the new generation becomes the default):

```sh
sudo bootctl set-default ""                        # drop the EFI override
sudo bootctl status | grep -E 'Default Entry|OneShot Entry'   # neither override left
sudo bootctl list                                  # the newest generation is (default)
```

Never leave the `set-default` override in place: it would pin every later
generation's boot to `$OLD`.

Roll back before keeping (the host is on the new generation; the old is
still the EFI default):

```sh
. /var/tmp/npu-enable/window.env
rollback-offline --list | tail -n 4                # $OLDGEN is listed
sudo bootctl set-default ""
sudo rollback-offline "$OLDGEN"                    # the profile back to generation $OLDGEN
test "$(readlink -f /nix/var/nix/profiles/system)" = "$RUN" && echo back
sudo bootctl status | grep -E 'Default Entry|OneShot Entry'   # neither override left
sudo bootctl list | grep -A8 '(default)' | grep -qF "init=$RUN/init" && echo default-is-run
sudo systemctl reboot                              # boots generation $OLDGEN
```

Reboot only after `back` and `default-is-run` printed. The boot builder
writes entries for the newest three profile generations only and makes the
one that starts the installed toplevel the `loader.conf` default; when none
of the three does, it falls back to the newest entry (`get_generations`,
`write_loader_conf` in the deployed `systemd-boot` builder) **[read on
host]**. So if three or more generations were added after `$OLDGEN`,
`default-is-run` does not print. Then make the old toplevel the newest
generation, as the stop path in section 4.3 does, and check again:
`sudo nix-env -p /nix/var/nix/profiles/system --set "$RUN"` and
`sudo "$RUN/bin/switch-to-configuration" boot`.

`rollback-offline <N>` (`modules/rollback-offline.nix`, on every host
through `modules/common.nix`) moves the system profile to generation N by
number and runs that generation's own `switch-to-configuration switch`,
which also rewrites the boot entries, with N as the `loader.conf` default
when N is among the newest three (above). **[read in code]** Not
`nix-env --rollback`: that means "the previous
generation", which is the wrong target once any generation was added during
the window (the stop path's `--set`, or a switch by hand). The `switch`
activates the old generation on the running system as well; the running
kernel keeps the IOMMU on until the reboot. To stage it for the reboot
without that live activation, use
`sudo nix-env -p /nix/var/nix/profiles/system --switch-generation "$OLDGEN"`
and `sudo /nix/var/nix/profiles/system/bin/switch-to-configuration boot`
instead of the `rollback-offline` line.

Roll back after keeping: the same commands without `set-default` (keeping
already cleared it), with the same `default-is-run` check, then a supervised
reboot. In Git: if the branch has already reached `main`, revert its merge
on `main` before the next fleet update run. The old generation's revision is
an ancestor of `main`, so the G-drift gate admits the host again, and a
switch to a `main` that still holds the branch would make `iommu=pt` the boot
default again.

Without a reboot, `sudo systemctl stop strix-fabric-clock-hold.service`
gives the clock back, and `sudo modprobe -r amdxdna` unbinds the NPU when no
process holds `/dev/accel/accel0`. The IOMMU stays on until the next boot.

Afterwards: record the window (`window.env`: `REV`, `TOP`, `RUN`, `OLDGEN`,
`OLD`, `NEW`; the section 4.5 output; the benchmark arms) as
`docs/npu-enable-<date>.json` on this branch and push it (login check
first). After a window you keep, merge the branch into `main` the same day,
with a merge commit (section 4.0, point 4).

## 5. Before/after GPU benchmark

Three arms, same binary, same weights, same commands:

| Arm | Boot | Fabric clock |
|---|---|---|
| A | current generation, `amd_iommu=off`, fresh boot (section 4.2) | auto |
| B | new generation, `iommu=pt` | auto |
| C | new generation, `iommu=pt` | held (`manual`, top FCLK) |
| A' (only if needed, below) | `$OLD` again, fresh boot | auto |

The workloads: Gufo's own `gufo bench` on the production Flash-Next artifact
(the route `qwen3.8-flash-next` loads this file), prefill 512, 2,048 and
8,192 tokens and 128 decoded tokens; and llama.cpp's `llama-bench` (the
`llama-cpp-rocm` build on strix's PATH) on the dense Qwen3-Embedding-8B Q8_0
GGUF, as a second, compute-bound prefill. Gufo's method applies: release
build, no other GPU work, cool down between runs, compare medians
(`docs/benchmarks.md`).

On strix, with `ARM` set to `A`, `B` or `C`:

```sh
ARM=A
OUT=/var/tmp/npu-enable-bench/$ARM; mkdir -p "$OUT"
FLASH=/var/lib/local-models/qwen38-flash-next-gguf/UD-Q4_K_XL/Qwen3.8-Flash-Next-UD-Q4_K_XL-00001-of-00004.gguf
EMB=/var/lib/local-models/qwen3-embedding-8b-q8-gguf/Qwen3-Embedding-8B-Q8_0.gguf
GPU=/sys/bus/pci/devices/0000:c2:00.0
AS_TOM="sudo systemd-run --wait --pipe --collect -p User=tom -p LimitMEMLOCK=infinity"

sudo systemctl stop llama-swap.service             # no route may load during the arm
{
  date -Is; uname -r; cat /proc/cmdline
  readlink -f /run/current-system/sw/bin/gufo /run/current-system/sw/bin/llama-bench
  for d in 0000:c2:00.0 0000:c3:00.1; do
    echo "$d iommu: $(cat /sys/bus/pci/devices/$d/iommu_group/type 2>/dev/null || echo none)"
  done
  uptime; echo "booted: $(readlink -f /run/booted-system)"; echo "running: $(readlink -f /run/current-system)"
  cat $GPU/power_dpm_force_performance_level $GPU/pp_dpm_fclk $GPU/fw_version/smc_fw_version
  echo "/dev/kfd users: $(sudo find /proc/[0-9]*/fd -lname /dev/kfd 2>/dev/null | cut -d/ -f3 | sort -u | tr '\n' ' ')"
} > "$OUT/env.txt" 2>&1
cat "$OUT/env.txt"                                 # stop if any process holds /dev/kfd
for run in 1 2 3; do
  sleep 120
  $AS_TOM /run/current-system/sw/bin/gufo bench --model "$FLASH" \
    --n-prompt 512,2048,8192 --n-gen 128 --repetitions 3 > "$OUT/gufo-$run.txt" 2>&1
  sleep 120
  $AS_TOM /run/current-system/sw/bin/llama-bench -m "$EMB" -ngl 999 -fa on \
    -p 512,2048 -n 128 -r 3 -o json > "$OUT/llama-$run.json" 2> "$OUT/llama-$run.err"
  echo "after run $run, /dev/kfd users: $(sudo find /proc/[0-9]*/fd -lname /dev/kfd 2>/dev/null | cut -d/ -f3 | sort -u | tr '\n' ' ')" >> "$OUT/env.txt"
done
sudo systemctl start llama-swap.service
```

A run during which another process opened the GPU (a demand unit outside
llama-swap, such as speech or Immich ML) does not count: check the
`after run` lines in `env.txt` and repeat it.

Reading it: the medians of pp512, pp2048 and pp8192 (Gufo) and pp512/pp2048
(llama.cpp) per arm, plus tg128. Before looking at B, take the spread of A's
nine Gufo runs per size. B is "no cost" when its median is within that
spread (and within 3%). A larger drop is the price of the IOMMU only when A
and B both ran on a fresh boot (`uptime` in each `env.txt`): an uptime effect
on GPU memory (fragmentation, huge pages) is not controlled otherwise, and
its size on this host is unmeasured. **[assumed]** If A ran on a
long-running system (the control reboot of section 4.2 was skipped) and B is
outside A's spread, run arm A' first, before keeping (section 4.7), while the
EFI default is still `$OLD`. Each step starts in a new SSH session, so it
reads the names from the file section 4.3 wrote:

```sh
. /var/tmp/npu-enable/window.env
sudo bootctl status | grep -E 'Default Entry|OneShot Entry'   # Default Entry: $OLD
sudo bootctl set-oneshot "$OLD"; sudo systemctl reboot        # go: the old generation
# after it answers:
. /var/tmp/npu-enable/window.env
test "$(readlink -f /run/booted-system)" = "$RUN" && echo booted-old   # amd_iommu=off in /proc/cmdline
#   run this section with ARM=A2
sudo bootctl set-oneshot "$NEW"; sudo systemctl reboot        # return: the new generation
# after it answers:
. /var/tmp/npu-enable/window.env
test "$(readlink -f /run/booted-system)" = "$TOP" && echo booted-new   # iommu=pt in /proc/cmdline
```

Without the file, `$OLD` is empty in the new session: `set-oneshot ""`
clears the one-shot, and the host boots its default instead. Before keeping
that default is `$OLD`, so the way back would then stay on the old
generation; after keeping it is the new one, so arm A2 would run on the new
generation. If keeping already happened, `set-oneshot "$OLD"` still goes, and
a plain reboot comes back. The `booted-*` lines and each `env.txt` show which
generation an arm ran on.

Then Tom decides, against the loss he fixed in section 4.0, whether the NPU
placement (privacy filter and stream guard) is worth the cost or both stay on
their CPU backends. C against B is the price of the hold, which only matters
once a model runs on the NPU beside the GPU.

The arm A results must be kept before the reboot: `/var/tmp` survives it on
this host, and the receipt goes into the branch (section 4.7).

## 6. After the window

- The NPU work queue (in the Gufo extension plans, not in this repository)
  starts here: the guard's NPU probe and parity, then the GPU+NPU soak with
  the clock held. Any hang is a stop.
- Run every NPU qualification from a shell through the wrapper
  `sudo systemd-run --wait --pipe --collect -p User=tom -p LimitMEMLOCK=infinity …`,
  never in a plain login shell: tom's sessions on strix have an 8 MiB
  locked-memory limit (`ulimit -l` over SSH: 8192 KiB, 2026-12-10)
  **[measured]**. amdxdna charges buffers created from a user address against
  `RLIMIT_MEMLOCK` unless the process holds `CAP_IPC_LOCK`
  (`amdxdna_get_ubuf`, `drivers/accel/amdxdna/amdxdna_ubuf.c`)
  **[read in code]**; whether Gufo's XRT path creates such buffers was not
  checked. **[assumed]**
- Only after that soak passes on this host: `myStrixCompute.npu.fabricClockHold.atBoot = true`
  (and the `wantedBy == [ ]` assert in `checks.fleet-connectivity` moves with it).
- Routes that use the NPU are added in `modules/gufo-models.nix` with
  `--npu` (or the extension's own option) when their extension is
  qualified; nothing here adds one.
- `pkgs/gufo-call-diarization.nix` keeps building Gufo without XRT, as it
  chose for its own reasons; enabling the NPU does not change it.

## 7. Status

| Item | State |
|---|---|
| Kernel/driver/IOMMU requirement | [read in code], Linux 7.3.4 |
| Firmware, module, device, groups on strix | [read on host] |
| Gufo's XRT and NPU designs in the deployed package | [read in code] [read on host] |
| Branch evaluation (both strix hosts, `checks.fleet-connectivity`) | [evaluated] |
| All 70 flake checks evaluate | [evaluated] |
| Toplevel, `fleet-connectivity`, `strix-fabric-clock`, `deadnix`, `nixos-only` | [built] on strix (`b398e5e9`) |
| Clock script `status` and level parsing | [read on host] |
| Clock script `hold`/`release`/failed hold on a fake sysfs tree; unit releases via `ExecStopPost` | [cpu-tested] in `checks.strix-fabric-clock`; on the GPU [to measure] |
| Boot fallback: `$OLD` found from the running generation, both IDs on the ESP | [written]; the lookup logic was run on a fake entries directory; the ESP itself is root-only and was not listed |
| Stop path that unstages the new generation, `window.env`, rollback by generation number with the `default-is-run` check, arm A' in both directions | [written] 2026-12-11, not run; the builder's default-entry rule [read on host] |
| Branch merged up to `main` before the window | not done: a window step (section 4.0, point 3); the per-host `compare.nix` command there [evaluated] for strix-worker on NAS (3fbd619f against 4de56ae0: equal) |
| Acceptable GPU prefill loss; the GPU lock and reopen signal | Tom's decisions, open; planning case 13-16% |
| Other hosts unchanged (`compare.nix`) | [evaluated]: strix-worker, nas, ps4-dummy equal; client differs only by the embedded flake source |
| NPU open from llama-swap's sandbox | [to measure], section 4.5 second smoke |
| IOMMU on, `amdxdna` bound, `/dev/accel/accel0`, XRT open | [to measure] at the reboot |
| GPU prefill cost of `iommu=pt` and of the clock hold | [to measure], section 5 |
| GPU+NPU concurrency on this host | [to measure] later, clock held |
