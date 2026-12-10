{
  config,
  lib,
  pkgs,
  ...
}:
# The XDNA2 NPU as a Gufo inference device (Tom, 2026-12-10). Only
# strix-coordinator opts in; strix-worker stays dormant and keeps the IOMMU
# off. docs/npu-enable.md holds the evidence, the supervised reboot, the
# rollback and the before/after GPU benchmark. Everything here is boot-time
# state: a switch alone changes nothing a running process sees.
#
# Gufo brings its own NPU runtime. Its release package links XRT 2.26 with
# the amdxdna plugin (lib/gufo/libgufo_npu_xrt.so, RUNPATH into Gufo's
# `xrt-amdxdna`) and ships the prebuilt NPU designs in share/gufo/npu. So no
# system XRT is installed here, and the nix-amd-ai NPU plane (a second XRT
# plus FastFlowLM) stays off. Gufo opens the NPU only for a model started
# with `--npu`; no existing route passes it.
#
# What the host provides:
#   * The IOMMU on, for two reasons in Linux 7.3.4. First, amdxdna refuses
#     to probe a device without an IOMMU group ("Running without IOMMU not
#     supported", aie2_init in drivers/accel/amdxdna/aie2_pci.c), so with
#     `amd_iommu=off` the driver does not bind and /dev/accel/accel0 never
#     appears. Second, each open binds the client's address space through
#     IOMMU SVA, a PASID (amdxdna_drm_open in amdxdna_pci_drv.c). The firmware
#     exposes the IOMMU (the host has an ACPI IVRS table). `iommu=pt` makes
#     identity mapping the default for every device, so DMA stays
#     untranslated as it was with the IOMMU off; the AMD driver already gives
#     PASID-capable devices (the GPU, the NPU) an identity domain.
#     `amd_iommu=on` is no option of this kernel.
#   * The in-tree driver: not blacklisted, it loads at boot by its PCI alias
#     (1022:17f0 rev 0x11) and reads amdnpu/17f0_11/npu_7.sbin from the
#     linux-firmware the host already carries.
#   * Device access: systemd's default rule makes accel nodes group render,
#     mode 0666; llama-swap's dynamic user is in render and video.
#   * Locked memory: llama-swap and the direct Gufo units already run with
#     LimitMEMLOCK=infinity (modules/gufo.nix), and Gufo's XRT populates the
#     NPU device heap instead of locking it.
let
  cfg = config.myStrixCompute.npu;

  # GPU and NPU work at the same time can raise Data Fabric errors and hang
  # Strix Halo hosts while the fabric clock changes speed (ROCm/TheRock#8709;
  # Gufo docs/install.md warns of the same). Holding FCLK at its top level
  # through amdgpu's documented power interface prevented it in the reports.
  # `manual` leaves the other clock domains free. The mechanism is the one in
  # ROCm/TheRock#8709. Halogen's deploy/host/halogen-fabric-clock
  # (halogen-flash-server cb44c51, all rights reserved) was consulted and not
  # copied.
  #
  # Usage: strix-fabric-clock hold|release|status [sysfs root, default /sys].
  # The root argument lets checks.strix-fabric-clock drive it on a fake tree.
  fabricClock = pkgs.writeShellApplication {
    name = "strix-fabric-clock";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.gawk
    ];
    text = ''
      sysfs=''${2:-/sys}

      devices() {
        for d in "$sysfs"/bus/pci/drivers/amdgpu/0000:*; do
          if [ -e "$d/pp_dpm_fclk" ] && [ -e "$d/power_dpm_force_performance_level" ]; then
            echo "$d"
          fi
        done
      }

      top_level() {
        awk -F: 'NF > 1 { level = $1 } END { print level }' "$1/pp_dpm_fclk"
      }

      held() {
        [ "$(cat "$1/power_dpm_force_performance_level")" = manual ] &&
          awk -v level="$2" '$1 == level ":" && /\*/ { found = 1 } END { exit !found }' "$1/pp_dpm_fclk"
      }

      found=0
      for d in $(devices); do
        found=1
        case "''${1:-status}" in
          hold)
            level=$(top_level "$d")
            echo manual > "$d/power_dpm_force_performance_level"
            # The kernel marks the level nearest a time-averaged FCLK reading
            # (smu_v14_0_0_emit_clk_levels), so the mark can trail the forced
            # level: wait up to 30 s. On failure give the clock back.
            ok=0
            if echo "$level" > "$d/pp_dpm_fclk"; then
              for _ in $(seq 60); do
                if held "$d" "$level"; then
                  ok=1
                  break
                fi
                sleep 0.5
              done
            fi
            if [ "$ok" = 0 ]; then
              echo auto > "$d/power_dpm_force_performance_level"
              echo "$d: fabric clock not held at level $level within 30 s; released (auto)" >&2
              exit 1
            fi
            echo "$d: fabric clock held at level $level"
            ;;
          release)
            echo auto > "$d/power_dpm_force_performance_level"
            echo "$d: released (auto)"
            ;;
          status)
            echo "$d: $(cat "$d/power_dpm_force_performance_level")"
            cat "$d/pp_dpm_fclk"
            ;;
          *)
            echo "usage: strix-fabric-clock hold|release|status [sysfs root]" >&2
            exit 2
            ;;
        esac
      done
      if [ "$found" = 0 ]; then
        echo "no amdgpu device with a fabric clock control" >&2
        exit 1
      fi
    '';
  };
in
{
  options.myStrixCompute.npu = {
    enable = lib.mkEnableOption "the XDNA2 NPU for Gufo (IOMMU on in passthrough mode, in-tree amdxdna)";

    keepAwake = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = ''
        Keep the NPU out of runtime suspend once amdxdna binds. The driver
        suspends it after 5 s idle, and Gufo measured about 110 ms more on
        the next request (Gufo docs/install.md).
      '';
    };

    fabricClockHold.atBoot = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Start strix-fabric-clock-hold.service at boot. Off until the GPU+NPU
        soak passes on this host; before that, start the unit by hand for
        any run that uses the GPU and the NPU together (docs/npu-enable.md).
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    boot.kernelParams = [ "iommu=pt" ];

    services.udev.extraRules = lib.optionalString cfg.keepAwake ''
      ACTION=="bind", SUBSYSTEM=="pci", DRIVER=="amdxdna", ATTR{power/control}="on"
    '';

    environment.systemPackages = [ fabricClock ];

    # Start holds the clock, stop gives it back to the driver. ExecStopPost
    # runs on a stop and after a failed or killed start, so the GPU is never
    # left in `manual` by this unit. A GPU reset also gives the clock back;
    # `strix-fabric-clock status` shows the state.
    systemd.services.strix-fabric-clock-hold = {
      description = "Strix Halo FCLK pinned to its highest DPM level for concurrent GPU and NPU work";
      after = [ "systemd-modules-load.service" ];
      wantedBy = lib.optional cfg.fabricClockHold.atBoot "multi-user.target";
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "${lib.getExe fabricClock} hold";
        ExecStopPost = "${lib.getExe fabricClock} release";
      };
    };
  };
}
