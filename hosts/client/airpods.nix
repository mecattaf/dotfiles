{
  config,
  lib,
  pkgs,
  ...
}:
{
  imports = [ ./airpods-pods.nix ];

  # podpower and podsd need exclusive access to the same control link.
  config = lib.mkIf (!config.myAirpods.pods.enable) {
    services.pipewire.wireplumber.extraConfig."52-airpods-call-profile" = {
      "wireplumber.settings"."bluetooth.autoswitch-to-headset-profile" = true;
    };
    environment.systemPackages = [ (pkgs.callPackage ../../pkgs/podpower { }) ];
  };
}
