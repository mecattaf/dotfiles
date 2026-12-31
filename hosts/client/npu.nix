{ lib, pkgs, ... }:
# The user-space half of the Zenbook's Intel NPU (Meteor Lake NPU 3720,
# 8086:7d1d). Tom, 2026-12-21: "my rulings gate are lifted, i don't want them
# to hinder your work." That reopens the surface ./hardware.nix kept closed,
# for this NPU only and for a feasibility test he codes himself: porting small
# speech-adjacent models to it with OpenVINO. The XDNA2 rules on the Strix
# hosts stand as written (modules/strix-npu.nix). Speech input, dictation and
# pods-linux stay off.
#
# What the host already had, read on the laptop on 2026-12-21 under Linux 7.3.4:
#   * intel_vpu bound to 0000:00:0b.0, scheduler mode HW.
#   * Firmware intel/vpu/vpu_37xx_v1.bin from linux-firmware
#     (hardware.enableRedistributableFirmware, modules/common.nix).
#   * /dev/accel/accel0 group render, mode 0666; tom is in render.
#   * intel-compute-runtime in hardware.graphics.extraPackages, through
#     nixos-hardware's common-cpu-intel. OpenVINO's GPU plugin is built for
#     OpenCL and finds that ICD under /run/opengl-driver, so the GPU baseline
#     needs nothing added.
#
# What the option adds, read in nixpkgs 23bf3288
# (nixos/modules/hardware/cpu/intel-npu.nix):
#   * intel-npu-driver's libze_intel_npu.so.1 in /run/opengl-driver/lib. The
#     Level Zero loader enables a driver only when its file exists in
#     LD_LIBRARY_PATH or, by a nixpkgs patch, in that directory. The driver
#     opens openvino-intel-npu-compiler by store path: on this NPU OpenVINO
#     compiles a model in the driver, not in its own plugin.
#   * npu-umd-test and npu-kmd-test on PATH.
#   * The driver's bundled firmware in hardware.firmware. Outranked below.
#
# Not here: a service, a model, a Gufo route, or the conversion toolchain,
# which is the flake's `npu` dev shell (docs/client-npu.md). npu-check is the
# one command installed; it carries OpenVINO's Python runtime with it.
{
  hardware.cpu.intel.npu.enable = true;

  # The option's firmware package carries its own intel/vpu/vpu_37xx_v1.bin,
  # and that copy would win. The firmware buildEnv settles a shared file name
  # by meta.priority before list order (nixpkgs
  # pkgs/build-support/buildenv/builder.pl): linux-firmware sets 6, the
  # driver's firmware output has the default 5, and the lower number wins.
  # nixpkgs pairs driver 1.38.0, whose copy Intel released as build 20260820,
  # with compiler npu_ud_2026_44, which Intel verified against build 20261028:
  # the copy in linux-firmware 20261124. The driver refuses a compiled model
  # newer than the loaded firmware's interface (npu_compiler_elf,
  # Version::checkVersionCompatibility). So linux-firmware's intel/vpu goes in
  # a second time at high priority, and this change leaves the kernel's
  # firmware alone. Only that directory: lib.hiPrio on all of linux-firmware
  # would also outrank rtl8761b-firmware's Bluetooth files. Remove once
  # intel-npu-driver ships firmware as new as linux-firmware's.
  hardware.firmware = [
    (lib.hiPrio (
      pkgs.runCommand "linux-firmware-intel-vpu" { } ''
        mkdir -p $out/lib/firmware/intel
        cp -r ${pkgs.linux-firmware}/lib/firmware/intel/vpu $out/lib/firmware/intel/
      ''
    ))
  ];

  # Hand-made venvs too: OpenVINO's wheels report usage to Google unless told not to (#952).
  environment.sessionVariables.OPENVINO_TELEMETRY_OPTOUT = "1";

  environment.systemPackages = [ (pkgs.callPackage ../../pkgs/npu-check { }) ];
}
