{ kernelPkgs, ... }:
# Share the held PC kernel while keeping stable NAS userspace.
{
  boot.kernelPackages = kernelPkgs.linuxPackages_7_4;
}
