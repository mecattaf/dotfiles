{
  lib,
  stdenv,
  fetchFromGitHub,
  kernel,
  kernelModuleMakeFlags,
}:
# Out-of-tree module for the Chipsea CS201x EC behind the DXP2800 GT front
# panel (Super I/O 0x2e/0x2f, not I2C). Built against the running kernel's
# headers only: the kernel itself is not rebuilt.
stdenv.mkDerivation {
  pname = "ugreen-cs201x";
  version = "0-unstable-2026-11-08-${kernel.version}";

  src = fetchFromGitHub {
    owner = "hmdkj";
    repo = "ugreen-dxp2800gt-drivers";
    rev = "9ab0de4340f35b093d764ca752dcca8dca08bfa6";
    hash = "sha256-ZL2Ga1n19H2H19oXJmvNeBpPTucV09um1jZ8BW7uZd8=";
  };

  nativeBuildInputs = kernel.moduleBuildDependencies;
  # Install through kbuild's modules_install: kernelModuleMakeFlags makes it
  # sign the module and write the .ko.cer that the aggregated module tree
  # requires (nixpkgs#575192); a plain copy of the .ko fails the system build.
  makeFlags = kernelModuleMakeFlags ++ [
    "KERNELRELEASE=${kernel.modDirVersion}"
    "KDIR=${kernel.dev}/lib/modules/${kernel.modDirVersion}/build"
    "INSTALL_MOD_PATH=${placeholder "out"}"
    "INSTALL_MOD_DIR=extra"
    "DEPMOD=true"
  ];
  buildFlags = [ "modules" ];
  installFlags = [
    "-C"
    "${kernel.dev}/lib/modules/${kernel.modDirVersion}/build"
    "M=$(PWD)"
  ];
  installTargets = [ "modules_install" ];

  meta = {
    description = "hwmon and multicolor LED driver for the CS201x EC in the UGREEN DXP2800 GT";
    homepage = "https://github.com/hmdkj/ugreen-dxp2800gt-drivers";
    license = lib.licenses.gpl2Only;
    platforms = [ "x86_64-linux" ];
  };
}
