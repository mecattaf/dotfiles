# strix-coordinator on Linux 7.4-rc6 with its NPU

Written 2026-12-12 on branch `kernel/strix-linux-7.4-rc6-20261212`. Tom,
2026-12-12: "npu enablement can be realized by bumping on the strix halo (and
only the strix halo) to linux 7.4 rc6". **Nothing here is deployed.** The
new generation is built on strix and staged nowhere. It becomes live only
through the supervised reboot in section 4, which Tom or the supervisor runs.

Evidence labels: **[read in code]** a source file says so; **[read on host]**
read-only inspection of strix-coordinator; **[evaluated]** a Nix evaluation
of this branch; **[built]** a Nix build on strix; **[written]** a procedure
step not yet run; **[to measure]** waits for the reboot.

## 1. What changes

| Where | Change |
|---|---|
| `flake.nix` input `nixpkgs-kernel-coordinator` | New held input, nixpkgs `9aa2ed1c`, the nixos-unstable-small revision `nixpkgs-fresh` is locked at. Pinned by revision, never a rolling input. |
| `hosts/strix-coordinator/default.nix` | `boot.kernelPackages = lib.mkForce …linuxPackages_testing` from that input (Linux 7.4-rc6), and `myStrixCompute.npu.enable = true`. |
| `modules/strix-npu.nix` (new) | The opt-in: kernel parameter `iommu=pt`, and assertions that `amd_iommu=off` and an `amdxdna` blacklist are absent. |
| `modules/strix.nix` | `amd_iommu=off` and the `amdxdna` blacklist apply only without the opt-in. strix-worker's parameter list keeps its order. |
| `checks.flake-lock` | Holds both kernel revisions. |
| `checks.fleet-connectivity` | client, nas and strix-worker build exactly the 7.3.4 kernel of `nixpkgs-kernel`; strix-coordinator builds exactly the 7.4-rc6 kernel of `nixpkgs-kernel-coordinator`; the NPU settings on the coordinator, the decommissioned ones on the worker; the nix-amd-ai NPU plane stays off on both; neither kernel input is a rolling input. |
| `tests/closet-topology`, `tests/nas-agent-host`, `tests/cutover-integration` | The kernel equalities they encoded now name the split (worker = NAS, NAS = client, both ≠ coordinator). |
| `AGENTS.md`, `DECISIONS.md`, comments | The new truth. |

What stays the same: `nixpkgs-kernel` and every NAS, client and strix-worker
closure (section 3); the firmware set; Gufo and every route; llama-swap's
unit; the nix-amd-ai NPU plane, FastFlowLM and `flm`, all off. No route passes
Gufo's `--npu`, so no model moves to the NPU.

## 2. Evidence

### The kernel

- At nixpkgs `9aa2ed1c`, `linuxPackages_testing.kernel` is `linux-7.4-rc6`
  (source `https://git.kernel.org/torvalds/t/linux-7.4-rc6.tar.gz`), drv
  `p6874ygf…-linux-7.4-rc6.drv`. Its `out`, `modules` and `dev` outputs
  (`9m7pvx3z…`, `d3br4zxf…`, `h1jm1mch…`) answer HTTP 200 on
  cache.nixos.org. **[evaluated]**
- The held `nixpkgs-kernel` (`b8ce2154`) only offers `linux_testing`
  7.4-rc2, so it could not be re-pinned to reach rc6. No override of the
  source tarball was needed. **[evaluated]**
- strix carries no kernel patches, no `structuredExtraConfig` and no extra
  module packages, so nothing had to be carried over or dropped.
  **[evaluated]**
- The 7.4-rc6 config has `DRM_ACCEL_AMDXDNA=m`, `AMD_IOMMU=y`,
  `IOMMU_SVA=y`, `FW_LOADER_COMPRESS_ZSTD=y`, landlock, yama and BPF LSM,
  `SP5100_TCO=m`, `DRM_AMDGPU=m`, `HSA_AMD=y`, `NFS_V4=m` and `KVM_AMD=m`.
  **[built]** (`linux-config-7.4-rc6`, fetched on strix)

### The NPU

Read in Linux v7.4-rc6 (`drivers/accel/amdxdna`, `drivers/iommu/amd/init.c`,
GitHub mirror of the tag) **[read in code]**:

- `amdxdna_pci_drv.c` binds `1022:17f0`; revision `0x11` selects
  `dev_npu5_info`, whose firmware path is `amdnpu/17f0_11/`. `aie2_init`
  tries `npu_7.sbin`, then `npu.sbin`.
- `aie2_init` fails with "Running without IOMMU not supported" when the
  device has no IOMMU group (`aie2_pci.c` line 506). With `amd_iommu=off`
  the driver cannot bind.
- `parse_amd_iommu_options` knows `fullflush`, `force_enable`, `off`,
  `force_isolation`, `pgtbl_v1/v2`, `irtcachedis`, `nohugepages` and
  `v2_pgsizes_only`, and prints "Unknown option" for anything else, so
  `amd_iommu=on` is no option. `iommu=pt` is used instead, as on the
  earlier `npu/strix-xdna` branch.

On the host and in the build:

- The NPU is `0000:c3:00.1`, revision `0x11`, no driver bound, no IOMMU
  group. The GPU is `0000:c2:00.0` (amdgpu), and the wired NIC `enp191s0`
  uses `r8169`. **[read on host]**
- The new toplevel's module tree has
  `7.4.0-rc6/kernel/drivers/accel/amdxdna/amdxdna.ko.xz`;
  `etc/modprobe.d/nixos.conf` blacklists only `mt7925e`; the kernel
  parameters are `amd_pstate=active iommu=pt amdgpu.gttsize=126976
  ttm.pages_limit=33554432 watchdog.stop_on_reboot=0 boot.panic_on_fail
  panic=30 root=fstab splash loglevel=4 lsm=landlock,yama,bpf`. **[built]**
- Firmware: the same `firmware` store path as the running system, with
  `amdnpu/17f0_11/npu_7.sbin.zst -> npu.sbin.1.1.2.65.zst`
  (linux-firmware 20260622). **[built]**
- Device access: systemd 261's `50-udev-default.rules` has
  `SUBSYSTEM=="accel", GROUP="render", MODE="0666"`. llama-swap, which
  starts Gufo, runs as a dynamic user in `render` and `video` with
  `LimitMEMLOCK=infinity` and no device policy. **[evaluated]**
- User space: nixpkgs packages no XRT. The deployed Gufo 0.41.0 carries
  `lib/gufo/libgufo_npu_xrt.so` and `share/gufo/npu`. **[read on host]**
- `nix store diff-closures /run/current-system <new>` lists only
  `linux: 7.3.4 → 7.4-rc6` and `initrd-linux: 7.3.4 → 7.4-rc6`; the
  parameters, the modprobe file and the revision stamp change without a
  version. **[built]**

Linux 7.3.4 already has the driver, this device ID and the same IOMMU
requirement. Moving to 7.4-rc6 is Tom's choice of driver; it is not a measured
requirement. Whether the NPU binds is **[to measure]** at the reboot.

## 3. Scope: the other hosts do not change

Every closure records `self.rev` (`modules/fleet-revision.nix`), so a raw
`toplevel.drvPath` differs between any two commits, for every host.
`tests/fleet-roles/compare.nix` pins the revision stamp. Against `origin/main`
(`1a22b152`), at this branch's first commit (`be8fafad`) **[evaluated]**:

| Host | Pinned toplevel derivation | Equal |
|---|---|---|
| nas | `fays9ha7…-nixos-system-nas-26.05.20260731.5b4f72e.drv` on both | yes |
| strix-worker | `cf3dx93d…-nixos-system-strix-worker-…drv` on both | yes |
| ps4-dummy | `3xqnsfry…-nixos-system-ps4-dummy-…drv` on both | yes |
| client | `d979aw53…` → `2rn3c44b…` | no, see below |
| strix-coordinator | `xsgvzlik…` → `rj3kb99v…` | no, intended |

The client's derivation differs on every commit to this repository, `main`
included. Its `dsh-domicile-client-payload` takes `inputs.dsh-domicile`, a
relative `path:` input, so its input is the whole flake source tree. Of the
16,150 derivations in the client closure, 19 differ, and the only one whose
inputs are otherwise unchanged is that payload. Its one changed input is the
source tree (`7pk4ixxx…-source` → `x2irlha5…-source`). The two files it
copies, `client_helper.py` and `protocol.py`, are byte-identical in both
trees. The other 18 are its dependents (`dsh-domicile-client`,
`system-path`, `etc`, units, the toplevel). No kernel, initrd or package of
the client changes. The pull request repeats this comparison at its head.

## 4. Activation (supervisor, later)

Run from the NAS as tom unless a step says strix. Keep the stages apart:
built, staged, rebooted, verified. **[written]**

### 4.0 Preconditions

1. Tom's go. Do not merge the pull request before the window. A merge lets
   the fleet update switch strix-coordinator to the new generation and make
   it the `loader.conf` default. The next unplanned reboot (power cut,
   watchdog reset) would then boot 7.4-rc6 unsupervised, with no one-shot
   fallback.
2. Nothing on strix must survive a reboot. `/tmp` is emptied at every boot
   (`boot.tmp.cleanOnBoot`), and `~/compute` and `~/.cache` are pruned. On
   2026-12-12, tom's HealthOS jobs ran from `/tmp/healthos-build`, with
   sqlite state in `i1-state`, `i4-state` and `q1-state`. Tom confirms that
   they are pushed, bundled or disposable. No GPU job is in flight, and no
   NAS build is running on strix (strix is the NAS's only builder).
3. `REV` is the pull request's head commit:
   `REV=$(gh pr view <N> --repo mecattaf/dotfiles --json headRefOid --jq .headRefOid)`.
4. `ssh strix-coordinator df -h /nix` must show at least 25 GB free.
5. Optional control step: the host booted generation 20, and generation 23
   runs. Generation 23 has the same kernel, initrd and kernel parameters as
   the boot, but its userspace has never been booted. It is the fallback
   below. A plain reboot onto it first proves the fallback.

### 4.1 Build (strix)

The checkout `/var/tmp/strix-linux-7.4-rc6/dotfiles` survives reboots
(`/var/tmp` is persisted).

```sh
ssh strix-coordinator df -h /nix
D=/var/tmp/strix-linux-7.4-rc6/dotfiles
fleet-exec strix-coordinator --cwd $D -- git fetch --quiet origin
fleet-exec strix-coordinator --cwd $D -- git checkout --quiet --detach "$REV"
fleet-exec strix-coordinator --cwd $D -- nix build \
  --out-link /var/tmp/strix-linux-7.4-rc6/out/strix-coordinator \
  .#nixosConfigurations.strix-coordinator.config.system.build.toplevel
ssh strix-coordinator nix store diff-closures /run/current-system /var/tmp/strix-linux-7.4-rc6/out/strix-coordinator
```

Expect only `linux` and `initrd-linux` 7.3.4 → 7.4-rc6, plus whatever reached
`main` after the running generation was built.

### 4.2 Stage, keeping 7.3.4 as the default (strix)

```sh
ssh strix-coordinator
REV=<head commit>
TOP=$(readlink -f /var/tmp/strix-linux-7.4-rc6/out/strix-coordinator)
RUN=$(readlink -f /run/current-system)
test "$RUN" = "$(readlink -f /nix/var/nix/profiles/system)" && echo same      # else stop
grep -qF "\"rev\":\"$REV\"" "$TOP/fleet-revision.json" && echo rev-ok          # else stop
grep -qw iommu=pt "$TOP/kernel-params" && readlink -f "$TOP/kernel" | grep -q linux-7.4-rc6 && echo top-ok
OLDGEN=$(for l in /nix/var/nix/profiles/system-*-link; do [ "$(readlink -f "$l")" = "$RUN" ] && basename "$l"; done | sed 's/system-\(.*\)-link/\1/' | tail -1)
sudo cat /sys/firmware/efi/efivars/LoaderEntry{Default,OneShot}-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f 2>/dev/null | wc -c   # 0: neither is set
printf '%s=%q\n' REV "$REV" TOP "$TOP" RUN "$RUN" OLDGEN "$OLDGEN" > /var/tmp/strix-linux-7.4-rc6/window.env
```

Go on only if `same`, `rev-ok` and `top-ok` printed and `OLDGEN` is a number.
Then stage the generation and set the two EFI variables:

```sh
sudo nix-env -p /nix/var/nix/profiles/system --set "$TOP"
sudo "$TOP/bin/switch-to-configuration" boot
entry() { sudo sh -c 'grep -lF "init=$1/init" /boot/loader/entries/*.conf' sh "$1" | xargs -rn1 basename; }
OLD=$(entry "$RUN"); NEW=$(entry "$TOP"); echo "old=$OLD new=$NEW"
if [ -n "$OLD" ] && [ -n "$NEW" ] && [ "$OLD" != "$NEW" ] \
   && [ "$(printf '%s\n' "$OLD" | wc -l)" = 1 ] && [ "$(printf '%s\n' "$NEW" | wc -l)" = 1 ]; then
  sudo bootctl set-default "$OLD"   # every later boot: the generation running now (7.3.4)
  sudo bootctl set-oneshot "$NEW"   # the next boot only: 7.4-rc6
  printf '%s=%q\n' OLD "$OLD" NEW "$NEW" >> /var/tmp/strix-linux-7.4-rc6/window.env
else
  echo "STOP: not exactly one entry each for the running and the new generation"
fi
efivar() { sudo cat "/sys/firmware/efi/efivars/$1-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f" 2>/dev/null | tail -c +5 | tr -d '\0'; echo; }
efivar LoaderEntryDefault                                      # must print $OLD
efivar LoaderEntryOneShot                                      # must print $NEW
sudo bootctl list | grep -E "id: ($OLD|$NEW)"                  # both entries are on the ESP
```

The variables are read directly because `bootctl status`'s labels for them
were not checked on this host. On 2026-12-12 both were absent, and
`LoaderEntrySelected` named generation 20's entry, which is no longer on the
ESP. **[read on host]**

`switch-to-configuration boot` changes nothing the running system uses. It
writes the new generation as `loader.conf`'s default; the EFI variable
`LoaderEntryDefault` overrides that. systemd-boot deletes
`LoaderEntryOneShot` when it reads it, so the 7.4-rc6 entry is tried exactly
once. With `configurationLimit = 3`, the ESP keeps generations 22, 23 and 24.
Stage nothing else before the reboot: a second generation would prune the
fallback's neighbours.

**If any check fails, unstage before leaving:**

```sh
. /var/tmp/strix-linux-7.4-rc6/window.env
sudo nix-env -p /nix/var/nix/profiles/system --switch-generation "$OLDGEN"
sudo "$RUN/bin/switch-to-configuration" boot
sudo bootctl set-default ""; sudo bootctl set-oneshot ""
sudo cat /sys/firmware/efi/efivars/LoaderEntry{Default,OneShot}-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f 2>/dev/null | wc -c   # 0
```

### 4.3 Reboot

```sh
ssh strix-coordinator sudo systemctl reboot
```

Wait for SSH (`10.42.0.2`, or Tailscale). If the host does not answer within
10 minutes, see 4.6.

### 4.4 Verify (strix, then NAS)

```sh
. /var/tmp/strix-linux-7.4-rc6/window.env
test "$(readlink -f /run/booted-system)" = "$TOP" && echo booted-new   # else 4.6
uname -r                                          # 7.4.0-rc6
cat /proc/cmdline                                 # iommu=pt, no amd_iommu=off
sudo journalctl -k -b --no-pager | grep -E 'iommu: Default domain|AMD-Vi|amdxdna'
#   iommu: Default domain type: Passthrough (set via kernel command line)
#   amdxdna 0000:c3:00.1: ... Load firmware amdnpu/17f0_11/npu_7.sbin, no error line
readlink /sys/bus/pci/devices/0000:c3:00.1/driver # …/amdxdna
ls -l /dev/accel/accel0                           # crw-rw-rw- root render
cat /sys/bus/pci/devices/0000:c3:00.1/iommu_group/type /sys/bus/pci/devices/0000:c2:00.0/iommu_group/type
ls -l /dev/kfd /dev/dri/renderD128
cat /sys/bus/pci/devices/0000:c2:00.0/mem_info_gtt_total   # 133143986176 before the reboot
sudo journalctl -k -b -p err --no-pager
systemctl --failed
systemctl is-active llama-swap nix-daemon tailscaled sshd
cat /sys/kernel/security/lsm                      # includes landlock,yama,bpf
cat /sys/class/watchdog/watchdog0/state           # active
findmnt -t nfs4                                   # /mnt/nas
lsmod | grep -E '^(ib_|rdma_|thunderbolt_ibverbs)' || echo "no RDMA (not configured)"
```

From the NAS:

```sh
curl -fsS http://strix-coordinator:8731/v1/models
printf '%s' '{"model":"utility","messages":[{"role":"user","content":"Reply with OK."}],"max_tokens":8}' | utility-model
```

The second command cold-loads Flash-Next on the GPU: it is the real ROCm
check on the new kernel. Any amdxdna or amdgpu error, a missing
`/dev/accel/accel0`, a failed unit or a failed request is a stop: take 4.5.

### 4.5 Keep it, or roll back while it runs

Keep it (after the checks pass, and a soak if Tom wants one):

```sh
sudo bootctl set-default ""     # loader.conf's default, the 7.4-rc6 generation, governs
sudo cat /sys/firmware/efi/efivars/LoaderEntryDefault-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f 2>/dev/null | wc -c   # 0
```

Then merge the pull request with a merge commit, not squash or rebase. That
makes `REV` an ancestor of `main`; until then the fleet update skips the host
(its G-drift gate).

Roll back (booted 7.4-rc6, something is broken):

```sh
. /var/tmp/strix-linux-7.4-rc6/window.env
sudo nix-env -p /nix/var/nix/profiles/system --switch-generation "$OLDGEN"
sudo "$RUN/bin/switch-to-configuration" boot
sudo bootctl set-default ""
sudo systemctl reboot
# then: readlink -f /run/booted-system = $RUN, uname -r = 7.3.4
```

Even before these steps, any reboot already returns to `$OLD`, because the
EFI default still names it. Leave the pull request unmerged.

### 4.6 It does not come back

A panic reboots after 30 s (`panic=30`, `boot.panic_on_fail`). A hang under
running systemd is reset by `sp5100_tco` after 2 minutes. Either way the next
boot is `$OLD`, because the one-shot was consumed. If neither SSH nor
Tailscale answers within 10 minutes, power-cycle the box in the closet: it
boots `$OLD` (7.3.4, `amd_iommu=off`). Then run the rollback block of 4.5,
without its reboot if `/run/booted-system` is already `$RUN`. Read the failed
boot with `journalctl -b -1` (the journal is persistent).

## 5. Risks of a headless rc boot

- An rc kernel gets no stable backports. It may regress amdgpu/KFD under
  the gfx1151 ROCm userland Gufo uses, the MES firmware pairing
  (`strix-halo-mes-firmware`), `r8169` (the only wired link), NVMe/ext4,
  the NFS client, USB4/Thunderbolt power delivery
  (`docs/usb4-pd-wedge-2026-08-21.md`), or KVM for microVMs.
- `iommu=pt` turns the IOMMU on for every device. The `npu/strix-xdna`
  branch's notes (`docs/npu-enable.md` there) cite Halogen crediting
  `amd_iommu=off` with 13–16% more GPU prefill. Nobody has measured that
  figure here. Benchmark before and after if prefill speed matters.
- An early hang before systemd runs is caught only if the TCO keeps counting
  through the firmware reset (`watchdog.stop_on_reboot=0`). That is
  unverified on this INSYDE firmware. Otherwise the box needs a manual power
  cycle, which then falls back.
- Boot counting is not configured, so a 7.4-rc6 boot that comes up but is
  broken is not rolled back by itself. Until 4.5's `set-default ""`, any
  reboot returns to 7.3.4; after it, a rollback is manual.
- A forgotten `LoaderEntryDefault` pins the boot to the old generation's
  entry even after later fleet switches, until that entry is pruned. Clear
  it in 4.5, whichever way the window ends.
- Generation 23, the fallback, has never been booted (see 4.0.5).
- The reboot kills tom's HealthOS jobs and empties `/tmp`, takes the NAS's
  only builder offline, and interrupts llama-swap.
- GPU and NPU work at once can hang Strix Halo hosts (ROCm/TheRock#8709).
  No route uses the NPU yet; the fabric-clock hold on `npu/strix-xdna`
  addresses that before any `--npu` route.
- `linux_testing` moves in nixpkgs. The pin is held, so 7.4 final or an rc7
  is a deliberate bump of `nixpkgs-kernel-coordinator`, with another
  supervised reboot.

## 6. Follow-ups, not in this change

- A user-space NPU consumer: a Gufo route with `--npu` (Gufo brings its XRT),
  plus the earlier branch `npu/strix-xdna`'s `keepAwake` udev rule and
  fabric-clock hold. That branch targets 7.3.4 and overlaps here in
  `modules/strix-npu.nix`, `modules/strix.nix` and `flake.nix`; rebase it on
  this change.
- Optional: `boot.loader.systemd-boot.bootCounting` for automatic fallback.
- Move `nixpkgs-kernel-coordinator` to Linux 7.4 final when it is released.
