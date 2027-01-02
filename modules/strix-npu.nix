{
  config,
  lib,
  ...
}:
# The XDNA2 NPU on strix-coordinator (Tom, 2026-12-12: "npu enablement can be
# realized by bumping on the strix halo (and only the strix halo) to linux 7.4
# rc6"). Only strix-coordinator opts in. Both hosts now use the same
# released kernel. strix-worker stays dormant with the
# IOMMU off and amdxdna blacklisted, as decommissioned on 2026-08-29. This is
# boot-time state: a switch alone changes nothing the running kernel sees.
#
# What the host provides, read in Linux 7.4-rc6:
#   * The in-tree driver. amdxdna is built as a module in nixpkgs' 7.4
#     (kernel/drivers/accel/amdxdna/amdxdna.ko.xz in its modules output). Not
#     blacklisted, it loads at boot by its PCI alias (1022:17f0; revision
#     0x11 selects npu5, amdxdna_pci_drv.c).
#   * The IOMMU on. aie2_init refuses a device without an IOMMU group
#     ("Running without IOMMU not supported", aie2_pci.c), so with
#     `amd_iommu=off` the driver never binds and /dev/accel/accel0 never
#     appears; each open then binds the client's address space through IOMMU
#     SVA. `iommu=pt` makes identity mapping the default for every device, so
#     NVMe and NIC DMA stay untranslated as they were with the IOMMU off; the
#     AMD IOMMU driver already gives PASID-capable devices (the GPU, the NPU)
#     an identity domain. `amd_iommu=on` is no option of this kernel.
#   * Firmware: npu5 asks for amdnpu/17f0_11/npu_7.sbin, then npu.sbin, from
#     the linux-firmware the host already carries
#     (hardware.enableRedistributableFirmware, modules/common.nix).
#   * Device access: systemd's 50-udev-default.rules makes accel nodes group
#     render, mode 0666; llama-swap's dynamic user, which starts Gufo, is in
#     render and video with LimitMEMLOCK=infinity (modules/gufo.nix).
#
# Not here: a user-space NPU runtime. The nix-amd-ai NPU plane (its XRT,
# FastFlowLM) stays off (modules/strix.nix), nixpkgs packages no XRT, and
# Gufo's own package brings XRT with the amdxdna plugin for a model started
# with `--npu`, as two routes in hosts/strix-coordinator/gufo-models.nix are.
let
  cfg = config.myStrixCompute.npu;
in
{
  options.myStrixCompute.npu.enable = lib.mkEnableOption "the XDNA2 NPU (IOMMU on in passthrough mode, in-tree amdxdna)";

  config = lib.mkIf cfg.enable {
    boot.kernelParams = [ "iommu=pt" ];

    # openvino-telemetry counts a missing consent file as consent and reports
    # to Google Analytics; this opts out ad hoc Python environments too (#952).
    environment.sessionVariables.OPENVINO_TELEMETRY_OPTOUT = "1";

    assertions = [
      {
        assertion = !(lib.elem "amd_iommu=off" config.boot.kernelParams);
        message = "myStrixCompute.npu: amdxdna cannot bind with amd_iommu=off.";
      }
      {
        assertion = !(lib.elem "amdxdna" config.boot.blacklistedKernelModules);
        message = "myStrixCompute.npu: amdxdna must not be blacklisted.";
      }
    ];
  };
}
