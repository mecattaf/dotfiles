{
  config,
  lib,
  ...
}:
let
  keep = 3;
in
{
  boot.loader.systemd-boot.configurationLimit = lib.mkDefault keep;

  # Age-based or delete-all sweeps would defeat offline rollback.
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "";
  };
  systemd.services.nix-gc = {
    # Stale roots go first, so this run can collect what they pinned.
    wants = [ "gc-root-reaper.service" ];
    after = [ "gc-root-reaper.service" ];
    environment = {
      GC_PROFILE = "/nix/var/nix/profiles/system";
      GC_NIX_ENV = "${config.nix.package.out}/bin/nix-env";
      GC_KEEP = toString keep;
    };
    preStart = builtins.readFile ./gc-retention-prune.sh;
  };
}
