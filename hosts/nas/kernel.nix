{ kernelPkgs, ... }:
# Follow the fleet's current kernel series (Tom, 2026-10-23, #584).
# The NAS keeps its stable userspace; its kernel comes from kernelPkgs, the
# held nixpkgs-kernel input the NAS, the client and strix-worker select their
# kernel from (strix-coordinator alone runs 7.4-rc6 from its own held input,
# Tom, 2026-12-12).
{
  boot.kernelPackages = kernelPkgs.linuxPackages_7_3;
}
