# strix-coordinator NPU enablement for Gufo

Written 2026-12-10 on branch `npu/strix-xdna`. Tom approved the change that
day; the switch and the supervised reboot are his and wait until the REAX
session has released the GPU. **Nothing here is deployed.** No GPU or NPU
work was run to write it.

Evidence labels: **[read in code]** a source file says so; **[read on host]**
read-only inspection of strix-coordinator (sysfs, journal, store paths, no
device opened); **[evaluated]** a Nix evaluation of this branch; **[built]** a
Nix build; **[declared]** a claim in someone else's documentation or issue,
not checked here; **[assumed]** reasoning not yet checked; **[to measure]**
waits for the reboot.

## 1. What the branch changes

| File | Change |
|---|---|
| `modules/strix-npu.nix` (new) | `myStrixCompute.npu.enable`: kernel parameter `iommu=pt`; a udev rule that keeps the NPU out of runtime suspend once `amdxdna` binds (`keepAwake`, default on); `strix-fabric-clock-hold.service` and the `strix-fabric-clock hold\|release\|status` command, not started at boot (`fabricClockHold.atBoot`, default off) |
| `modules/strix.nix` | `amd_iommu=off` and the `amdxdna` blacklist only apply when the opt-in is off |
| `hosts/strix-coordinator/default.nix` | `myStrixCompute.npu.enable = true` |
| `flake.nix` (`checks.fleet-connectivity`) | The decommission asserts now pin the new state: `iommu=pt` on the coordinator, no `amd_iommu=off`/`on`, `amdxdna` not blacklisted, llama-swap with unlimited memlock and no device policy, the clock hold not boot-wanted, the nix-amd-ai NPU plane off on both hosts, and the worker unchanged |
| `AGENTS.md` | Dated paragraph "Gufo NPU enablement (Tom, 2026-12-10)"; the 2026-08-29 decommission is marked superseded in part |
| `modules/strix-ai.nix`, `flake.nix` comments | XRT now comes from Gufo's package, not from nix-amd-ai |

What stays the same: the held kernel (7.3.4, `nixpkgs-kernel`), every
kernel package and input, the firmware set, Gufo and every route, llama-swap's
unit, strix-worker (it keeps `amd_iommu=off` and the blacklist). No route
passes `--npu`, so no existing model moves to the NPU.

## 2. Evidence

### The IOMMU must be on

- `amdxdna_drm_open` (Linux 7.3.4, `drivers/accel/amdxdna/amdxdna_pci_drv.c`)
  binds the opening process with `iommu_sva_bind_device` and gets a PASID. If
  that fails and no debugfs carveout is configured, the open fails with
  `-EINVAL` ("PASID unavailable and carveout not configured"). The only other
  mode, `force_iova`, also needs an IOMMU group (`amdxdna_iommu_init`).
  With `amd_iommu=off` there is neither, so Gufo's `npu::Device::Open` cannot
  succeed. **[read in code]**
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

### What enabling may cost the GPU

Halogen credits `amd_iommu=off` with 13-16% more GPU prefill. **[declared]**
No measurement of `iommu=pt` on the GPU was found. The GPU has an identity domain either way
(above), so the remaining differences are interrupt remapping and the
IOMMU's presence in the path. **[assumed]** The before/after benchmark
decides; nothing here claims a number.

## 3. What was checked on this branch

- `nixosConfigurations.strix-coordinator`: kernel parameters
  `amd_pstate=active iommu=pt amdgpu.gttsize=126976 ttm.pages_limit=33554432
  watchdog.stop_on_reboot=0 …`, blacklist `[ mt7925e ]`, the hold unit with
  `wantedBy = [ ]`, llama-swap `LimitMEMLOCK=infinity`,
  `hardware.amd-npu.enable = false`. **[evaluated]**
- `nixosConfigurations.strix-worker`: unchanged settings (`amd_iommu=off`,
  `amdxdna` blacklisted); its toplevel differs from `origin/main` only in
  `nixos-version` (the revision label). **[evaluated]**
- The coordinator's toplevel differs from `origin/main` in `boot.json` (the
  command line), the initrd and `etc/modprobe.d/nixos.conf` (the blacklist),
  the extra udev rules, the new unit and command, and `nixos-version`; the
  kernel derivation is the held one. **[evaluated]**
- All 69 `checks.x86_64-linux` derivations evaluate (NAS, 2026-12-10, with
  the Nix files of commit 8c83d133). **[evaluated]**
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
  **[read on host]** `hold` and `release` write sysfs and were not run.

## 4. The supervised reboot (Tom)

Run from NAS as tom unless a step says strix. Keep the stages apart: built,
staged, rebooted, verified.

### 4.0 Preconditions

1. The REAX session has released the GPU and Tom has removed
   `/var/tmp/gufo-unlimited-svg/GPU-CLOSED` on strix. The benchmark is GPU
   work; never take another session's lock.
2. The branch is the one to boot:
   `git ls-remote https://github.com/mecattaf/dotfiles refs/heads/npu/strix-xdna`
   and set `REV` to that commit.
3. Decide about `main` first. The nightly fleet update switches whatever
   `main` holds. If this branch is not merged by then, the next nightly
   switch stages `amd_iommu=off` again for the next boot and removes the udev
   rule and the clock unit from the running system (the running kernel keeps
   its IOMMU setting until a reboot). Merge it right after a successful
   window, or pause the nightly job for the window.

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

### 4.2 Benchmark arm A (before, current generation)

On strix, with the GPU lane free. Section 5 has the script; run it with
`ARM=A`. Keep the results: `/var/tmp/npu-enable-bench/A/`.

### 4.3 Stage the new generation, boot it once

On strix:

```sh
sudo bootctl status | grep -E 'Default Entry|OneShot Entry'   # expect nothing yet
TOP=$(readlink -f /var/tmp/npu-enable/out/strix-coordinator)
sudo nix-env -p /nix/var/nix/profiles/system --set "$TOP"
sudo "$TOP/bin/switch-to-configuration" boot
OLD=$(bootctl status 2>/dev/null | awk '/Current Entry:/ {print $3}')
NEW=$(basename "$(sudo grep -l "init=$TOP/init" /boot/loader/entries/*.conf)")
echo "old=$OLD new=$NEW"                          # both non-empty, different
sudo bootctl set-default @current                 # any later boot: the running (old) generation
sudo bootctl set-oneshot "$NEW"                   # the next boot only: the new one
sudo bootctl status | grep -E 'Current Entry|Default Entry|OneShot Entry'
```

`bootctl status` must print `Default Entry: $OLD` and `OneShot Entry: $NEW`
(systemd 261 prints both lines when the EFI variables are set); otherwise
stop and do not reboot. The EFI default overrides the `default` that
`switch-to-configuration boot` wrote to `loader.conf` (`man loader.conf`).
`boot` changes nothing the running system uses.

The one-shot is the safety net: the host is headless, and if the new boot
panics (`panic=30`), hangs under the armed watchdog (`sp5100_tco`, 2 min,
`watchdog.stop_on_reboot=0`) or is power-cycled, systemd-boot starts the old
generation.

### 4.4 Reboot

```sh
ssh strix-coordinator sudo systemctl reboot
```

Wait for SSH (Gufo models load on demand, so nothing big starts at boot). If
the host does not answer within 10 minutes, power-cycle it: it comes back on
the old generation.

### 4.5 Verify (strix)

```sh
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
stop: take the rollback.

### 4.6 Benchmark arms B and C (after)

Run section 5 with `ARM=B` (clock free). Then hold the clock and run
`ARM=C`:

```sh
sudo systemctl start strix-fabric-clock-hold.service
strix-fabric-clock status                          # manual, '*' on the top level
# ARM=C run
sudo systemctl stop strix-fabric-clock-hold.service   # back to auto
```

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
sudo bootctl set-default ""
sudo nix-env -p /nix/var/nix/profiles/system --rollback
sudo /nix/var/nix/profiles/system/bin/switch-to-configuration boot
sudo systemctl reboot                              # boots the old generation
```

Roll back after keeping: the same three commands (or switch the previous
toplevel recorded in the receipt with `switch-to-configuration boot`), then a
supervised reboot; in Git, revert the branch commits before `main` takes them.

Without a reboot, `sudo systemctl stop strix-fabric-clock-hold.service`
gives the clock back, and `sudo modprobe -r amdxdna` unbinds the NPU when no
process holds `/dev/accel/accel0`. The IOMMU stays on until the next boot.

Afterwards: record the window (commit `REV`, `$OLD`/`$NEW`, the section 4.5
output, the three benchmark arms) as `docs/npu-enable-<date>.json` on this
branch, and merge it (section 4.0, point 3).

## 5. Before/after GPU benchmark

Three arms, same binary, same weights, same commands:

| Arm | Boot | Fabric clock |
|---|---|---|
| A | current generation, `amd_iommu=off` | auto |
| B | new generation, `iommu=pt` | auto |
| C | new generation, `iommu=pt` | held (`manual`, top FCLK) |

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
RUN="sudo systemd-run --wait --pipe --collect -p User=tom -p LimitMEMLOCK=infinity"

sudo systemctl stop llama-swap.service             # no route may load during the arm
{
  date -Is; uname -r; cat /proc/cmdline
  readlink -f /run/current-system/sw/bin/gufo /run/current-system/sw/bin/llama-bench
  for d in 0000:c2:00.0 0000:c3:00.1; do
    echo "$d iommu: $(cat /sys/bus/pci/devices/$d/iommu_group/type 2>/dev/null || echo none)"
  done
  cat $GPU/power_dpm_force_performance_level $GPU/pp_dpm_fclk $GPU/fw_version/smc_fw_version
  echo "/dev/kfd users: $(sudo find /proc/[0-9]*/fd -lname /dev/kfd 2>/dev/null | cut -d/ -f3 | sort -u | tr '\n' ' ')"
} > "$OUT/env.txt" 2>&1
cat "$OUT/env.txt"                                 # stop if any process holds /dev/kfd
for run in 1 2 3; do
  sleep 120
  $RUN /run/current-system/sw/bin/gufo bench --model "$FLASH" \
    --n-prompt 512,2048,8192 --n-gen 128 --repetitions 3 > "$OUT/gufo-$run.txt" 2>&1
  sleep 120
  $RUN /run/current-system/sw/bin/llama-bench -m "$EMB" -ngl 999 -fa on \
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
spread (and within 3%); a larger drop is the real price of the IOMMU, and
Tom decides whether the NPU placement (privacy filter and stream guard) is
worth it or both stay on their CPU backends. C against B is the price of the
hold, which only matters once a model runs on the NPU beside the GPU.

The arm A results must be kept before the reboot: `/var/tmp` survives it on
this host, and the receipt goes into the branch (section 4.7).

## 6. After the window

- The NPU work queue (in the Gufo extension plans, not in this repository)
  starts here: the guard's NPU probe and parity, then the GPU+NPU soak with
  the clock held. Any hang is a stop.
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
| All 69 flake checks evaluate | [evaluated] |
| Toplevel, `fleet-connectivity`, `deadnix`, `nixos-only` | [built] on strix |
| Clock script `status` and level parsing | [read on host]; `hold`/`release` not run |
| IOMMU on, `amdxdna` bound, `/dev/accel/accel0`, XRT open | [to measure] at the reboot |
| GPU prefill cost of `iommu=pt` and of the clock hold | [to measure], section 5 |
| GPU+NPU concurrency on this host | [to measure] later, clock held |
