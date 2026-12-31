{
  lib,
  llama-swap,
}:
# Nixpkgs lagged llama-swap's official release on 2026-12-26 (280 against
# 286). Reuse its recipe; a nixpkgs version at or above this target takes
# over again.
if lib.versionOlder llama-swap.version "286" then
  llama-swap.overrideAttrs (old: {
    version = "286";
    # The recipe's tag follows the version. Its postFetch still writes COMMIT
    # and SOURCE_DATE_EPOCH, so this is not the plain tarball hash.
    src = old.src.override {
      hash = "sha256-g0eGQbeaNOCK0dzQn1xCaUDMHKlTPVdbGieL9QWt7So=";
    };
    # go.sum is unchanged from 280.
    vendorHash = "sha256-ESaG4DYGGlK+tPM9qHMcDSI0TLkg+DdMC6E8ik0jxIw=";
    # v282 added cmd/svg-generator, which writes README assets. The recipe's
    # install phase fails on a binary it does not sort into an output.
    excludedPackages = old.excludedPackages ++ [ "cmd/svg-generator" ];
  })
else
  llama-swap
