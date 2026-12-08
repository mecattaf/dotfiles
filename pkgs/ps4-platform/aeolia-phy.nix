{ lib, callPackage }:
let
  original = callPackage ./universal.nix { };
  originalRelease = "7.2.11-psx-ps4-dummy-universal3";
  localVersion = "-psx-ps4-dummy-universal3";
  release = "${originalRelease}-aeolia-phy1";
  patch = ./patches/0001-sky2-aeolia-poll-phy.patch;
  kernel = original.overrideAttrs (old: {
    pname = "${old.pname}-aeolia-phy";
    version = release;
    # Same pinned source; only the downstream patch/release identity changes.
    __intentionallyOverridingVersion = true;
    # Native stdenv hook: the pinned psX series and 0045 IRQ fix run first.
    postPatch = (old.postPatch or "") + ''
      git apply --check ${patch}
      git apply ${patch}
    '';
    configurePhase =
      lib.replaceStrings [ localVersion ] [ "${localVersion}-aeolia-phy1" ]
        old.configurePhase;
    installPhase = lib.replaceStrings [ originalRelease ] [ release ] old.installPhase;
    passthru = old.passthru // {
      modDirVersion = release;
      kernelRelease = release;
      hardwareScope = "Optional original PS4 Aeolia PHY polling experiment; no physical qualification";
      aeoliaPhyPollingDefault = false;
      aeoliaPhyDonor = "20a5b195d3637a07fe2fa272d9c46178c8bb4010";
    };
    meta = old.meta // {
      description = "Optional Linux psX Aeolia PHY polling kernel, disabled by default";
    };
  });
  compileCheck = kernel.overrideAttrs (old: {
    pname = "${old.pname}-driver-check";
    buildPhase = ''
      runHook preBuild
      make -j"$NIX_BUILD_CORES" ARCH=x86_64 CC=gcc HOSTCC=gcc drivers/net/ethernet/marvell/sky2.o
      runHook postBuild
    '';
    installPhase = ''
      mkdir -p "$out"
      cp drivers/net/ethernet/marvell/sky2.{o,c,h} "$out/"
      cp .config "$out/config"
      cp COPYING ${patch} "$out/"
      printf '%s\n' ${lib.escapeShellArg release} > "$out/kernel-release"
      (cd "$out"; sha256sum sky2.o sky2.c sky2.h config > SHA256SUMS)
    '';
    dontFixup = true;
    meta = old.meta // {
      description = "Compile-only proof for the optional original PS4 Aeolia sky2 driver";
    };
  });
in
assert original.kernelRelease == originalRelease;
{
  inherit kernel compileCheck;
}
