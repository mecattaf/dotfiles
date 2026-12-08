{ kernelPkgs, ... }:
# Follow the fleet's current kernel series (Tom, 2026-10-23, #584).
# The NAS keeps its stable userspace; its kernel comes from kernelPkgs, the
# held nixpkgs-kernel input every host selects its kernel from.
{
  boot.kernelPackages = kernelPkgs.linuxPackages_7_3;
}
