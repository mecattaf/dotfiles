{
  config,
  inputs,
  lib,
  osConfig,
  ...
}:
# Communications: the user service that runs `cordis` from the module's
# generated cordis.yml (crm and mail over one SQLite), on the brain host only.
# The module's defaults name no host. The host-local values (Worker URL, owner
# id, tailnet name, tokens, own addresses) live in the 0600 files under the
# module's configDir, outside this repository, and the service merges its host
# config over these settings at boot. Only the blob root is set here: the raw
# mail and its attachments sit on the NAS SSD inside the communications
# agency, next to its SQLite in stateDir (Tom, 2026-12-09: "i expect the 10gb
# or so email copy to live on the ssd of the NAS actually"). blobMount keeps
# its null default: /home is always mounted, so there is no nofail disk to
# guard. The module has one blob root for both buckets (mail-raw, crm-files),
# so attachments live there too.
let
  cfg = config.services.communications;
in
{
  imports = [ inputs.communications.homeManagerModules.default ];

  config = lib.mkIf (osConfig.myFleet.has "brain") {
    services.communications = {
      enable = true;
      blobRoot = "${cfg.stateDir}/blobs";
    };

    # The crm and mail wrappers (dot_local/bin) exec the CLIs through this GC
    # root; home.nix's binDir keeps them off non-brain hosts.
    home.file.".local/state/agency/communications/cli".source = cfg.package;
  };
}
