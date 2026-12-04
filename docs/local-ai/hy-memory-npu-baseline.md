# Hy-Memory NPU comparison preparation

Tom requested this comparison on 2026-12-04 alongside the original BF16
Gufo implementation, the official full-Q8 GGUF, and Gufo's Hy4. This patch
prepares only the coordinator's hardware plumbing. It has not been deployed;
no driver was loaded and no boot setting was changed during preparation.

The native BF16 implementation must work before comparative evaluation.

## Proposed host change

`hosts/strix-coordinator/default.nix` enables the existing
`hardware.amd-npu.enable` and `enableNPU` options. The pinned module supplies
the kernel module, XRT and its XDNA plugin, device permissions and PAM memlock
limits. The shared Strix module now derives its `amdxdna` blacklist and
`amd_iommu` choice from that native option. The coordinator uses translated
`amd_iommu=on`; the dormant worker retains `amd_iommu=off` and the blacklist.
The kernel series and GPU memory parameters retain their current values.

The upstream module at
[`09407d22`](https://github.com/noamsto/nix-amd-ai/blob/09407d22301e04dd075e125c6bef5c57a0ed5536/modules/amd-npu.nix)
does not add IOMMU kernel parameters itself. Its packaged FastFlowLM is
0.9.45, older than Hy-Memory's minimum 1.0.13. Therefore
`enableFastFlowLM`, `enableLemonade`, `enableROCm` and image generation stay
disabled. There is no FLM server, utility route, old model roster or model
download on startup. The comparison uses the isolated, verified 1.0.14
portable XRT runtime.

`runtime-test --allow-npu /dev/accel/accel0 -- ...` exposes only the selected
accelerator node, with the same exact-path, character-device, permission and
symlink guards as the GPU flags. It retains the private runtime directory,
PID/IPC namespaces and cleared session variables. Synthetic `/dev/null`
fixtures exercise the boundary; a real-device test remains pending.

## Observed readiness before any change

On 2026-12-04 the coordinator reported Ryzen AI MAX+ 395, kernel 7.3.4,
PCI device `1022:17f0` at `0000:c3:00.1`, revision `0x11`. The device was
disabled and unbound. The kernel has `CONFIG_DRM_ACCEL_AMDXDNA=m` and its
module is present. Protocol-7 firmware for `17f0_11`, version 1.1.2.65,
is already in the firmware tree. No `/dev/accel/accel0`, XRT command or FLM
installation was present; the login shell's soft and hard memlock limits
were both 8192 KiB. The NPU had no IOMMU group under `amd_iommu=off`.

The exact
[Linux 7.3.4 open path](https://github.com/gregkh/linux/blob/v7.3.4/drivers/accel/amdxdna/amdxdna_pci_drv.c)
attempts SVA binding and requires a valid PASID unless special reserved
carveout memory is configured. The
[IOVA alternative](https://github.com/gregkh/linux/blob/v7.3.4/drivers/accel/amdxdna/amdxdna_iommu.c)
also requires an IOMMU group. No carveout is configured here. Loading the
module alone would not establish a working normal XRT path under the
current boot parameters.

The [official Linux setup guide](https://fastflowlm.com/docs/install_lin/)
requires XDNA2, firmware at least 1.1, a suitable kernel/driver, working XRT
device discovery and sufficient memlock. Its `flm validate` check of DRM
is distinct from XRT opening the device for execution; both must pass.

## Runtime and model pins

| Item | Exact identity |
| --- | --- |
| FastFlowLM | [v1.0.14](https://github.com/ROCm/FastFlowLM/releases/tag/v1.0.14), commit `7ad6ebdabff0464e4bb6ff3b6c5bf964bf0f65a4` |
| Portable Linux XRT archive | `fastflowlm_1.0.14_linux.tar.gz`, 50,608,062 bytes, SHA256 `5b72ad4292e7348d6aa7170c26527aa5a5ea87a49557dd19290fadd4fbf3291c` |
| NPU model | [`FastFlowLM/Hy-Memory-30B-A3B-NPU2`](https://huggingface.co/FastFlowLM/Hy-Memory-30B-A3B-NPU2/tree/f658a85cb55b4307b4505e5d780b9927e1516b46), revision `f658a85cb55b4307b4505e5d780b9927e1516b46` |
| `model.q4nx` | 17,870,824,616 bytes, SHA256 `62f6880181efe868f118bb1de927e4811dd43160276158e02abeb35fdcdafda9` |

The portable archive includes matching Hy-Memory engine/kernels and XRT 2.25
with its XDNA plugin. The unmodified wrapper ran `--version` and `--help`
inside `runtime-test` on the coordinator. This proves userspace startup,
not NPU execution. Its temporary preparation directory is
`/tmp/hymemory-baselines/flm-1.0.14` on the coordinator; retain the archive
outside `/tmp` before an attended reboot, which clears that filesystem.

Model bytes enter the NAS Library through the existing checksum-verifying
`library-fetch` scoped manifest, artifact ID
`hy-memory-30b-a3b-flm-q4-npu2`. The five runtime files total 17,880,365,330
bytes. Acquisition completion and a separate explicit compute loan must
be recorded before running. Never let `flm serve` fetch missing files.

The [current model guide](https://fastflowlm.com/docs/models/hy-memory/)
describes Q4_K experts/projections, Q8_0 head and a 16k context. The pinned
1.0.14 catalog instead defaults to 32k with 4096-token prefill chunks.
Set an explicit context at or below 16k for the first comparison and record
the effective setting; do not silently substitute either default.

## Historical reason and limits of the change

The 2026-08-29 retirement followed Tom's statement that he no longer needed
the NPU and wanted IOMMU off like the worker. It was deliberate, with
FastFlowLM retired and the module later blacklisted when the in-tree driver
automatically bound after the kernel upgrade. Commit `e1bd623e` explicitly
says to remove the blacklist on revival. A separate boot investigation
considered NPU enablement as a possible contributor to an AMDGPU failure;
the evidence read here does not establish that causal link.

Changing IOMMU can affect the unified-memory GPU path. This patch therefore
does not imply that the new configuration is GPU qualified. Preserve the
original BF16 and Q8 measurements before the boot change, then repeat the
same Gufo smoke and resource measurements after it.

## Build, activation and rollback boundary

This is Codex's current execution and coordination plan, not an additional
user policy. A host reboot decision is pending because it affects the live
compute workload and existing service. Preparation has not activated it.

The inspected rollback anchors are current generation21,
`/nix/store/lkbnas5xma1smc2a6kdc3bi5zhb8nkj8-nixos-system-strix-coordinator-26.11.20260723.e2587ca`,
source `e2ee494237f35f3bd3319a33d45c1a220c5dd21f`, and booted generation20,
`/nix/store/lh0ndjgcmdfw5fl99b7ljrw482a6jmmv-nixos-system-strix-coordinator-26.11.20260723.e2587ca`.
The prep branch is based exactly on generation21's source, excluding later
unrelated Domicile and Chrome updates.

1. Evaluate the coordinator configuration and `fleet-connectivity` check on
   NAS. Verify only the coordinator enables native NPU plumbing, the worker
   remains disabled, and no FLM/Lemonade service appears. Build the check and
   `nixosConfigurations.strix-coordinator.config.system.build.toplevel` on
   strix-coordinator through the native remote builder after checking that
   `/nix` has at least 25 GB free. No local NAS fallback.
2. Before asking for boot approval, record the old booted system and current
   system paths, selected generation, free disk/RAM, journal baseline,
   active jobs and recovery access. Retain the old generation, runtime
   archive and model receipts on persistent storage. The existing native
   host configuration also installs the updated `runtime-test` from the
   immutable dotfiles home profile; do not replace the live script by hand.
3. Only after explicit supervised approval, install the reviewed closure
   for the next boot. Changing a kernel command line requires a reboot;
   a `switch`, module reload or BIOS change is not a substitute. Keep the
   existing host activation protocol and independent Tailscale recovery.
4. After the supervised boot, confirm `amd_iommu=on`, kernel 7.3.4 (or the
   reviewed stable 7.3 point release), the bound device, `/dev/accel/accel0`,
   firmware 1.1.x and adequate limits in a fresh login. Check both DRM
   validation and XRT execution discovery, then a short Hy-Memory request
   through the isolated runtime and private `runtime-test --allow-npu`.
5. Before any comparison, run the established Gufo GPU smoke and native
   arithmetic checks, compare output tokens and memory/latency against the
   preboot measurements, and inspect kernel logs for AMDGPU/XDNA faults or
   unexpected coredumps. Schedule GPU and NPU work separately for the first
   pass. Do not restart the user manager or suppress failures.
6. If device readiness or GPU stability fails, stop the test process and
   retain logs. Use the boot loader's retained previous generation in a
   supervised reboot, then verify the prior `amd_iommu=off`, NPU blacklist
   and Gufo behavior. Restore the earlier system generation for subsequent
   boots using the fleet's normal rollback procedure. No unload of AMDGPU,
   live credential changes or model deletion is part of recovery.

Preparation checks: the coordinator/worker configuration evaluation and
`fleet-connectivity` build passed. The complete candidate system image built
on compute. The candidate kept the current Gufo executable and Linux kernel
store paths exactly; the closure diff adds XRT/plugin dependencies. The
private runtime regression suite ran 37 tests: 34 passed and three real-KVM
cases skipped, including seven passing new NPU cases using synthetic
character devices. Actual NPU execution and GPU behavior with IOMMU on
remain untested.
