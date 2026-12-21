{
  config,
  lib,
  pkgs,
  ...
}:
{
  options.myDisplay.enable = lib.mkOption {
    type = lib.types.bool;
    readOnly = true;
    default = config.myFleet.has "seat";
    description = "Whether this host runs a physical desktop and greeter.";
  };

  config = lib.mkIf config.myDisplay.enable {
    boot.plymouth.enable = true;
    services.greetd =
      let
        session = "${config.programs.domicilePhysical.sessionPackage}/bin/domicile-physical-session";
      in
      {
        enable = true;
        settings.default_session = {
          command = "${pkgs.greetd}/bin/agreety --cmd ${session}";
          user = "greeter";
        };
        settings.initial_session = {
          command = session;
          user = "tom";
        };
      };
    security.pam.services.greetd.enableGnomeKeyring = true;

    security.rtkit.enable = true;
    services.pipewire = {
      enable = true;
      alsa.enable = true;
      pulse.enable = true;
      jack.enable = true;
    };

    hardware.bluetooth.enable = true;
    services.fprintd.enable = true;
    services.gvfs.enable = true;
    services.udisks2.enable = true;
    programs.dconf.enable = true;
    xdg.portal = {
      enable = true;
      extraPortals = [ pkgs.xdg-desktop-portal-gtk ];
      config.common.default = lib.mkDefault "*";
    };

    environment.sessionVariables = {
      QT_QPA_PLATFORMTHEME = "qt6ct";
      NIXOS_OZONE_WL = "1";
    };
    environment.systemPackages = with pkgs; [
      wl-clipboard
      glib
      # Unwrapped GTK apps need the compiled schemas on XDG_DATA_DIRS.
      (runCommand "gsettings-desktop-schemas-on-xdg-data-dirs" { } ''
        mkdir -p $out/share/glib-2.0/schemas
        cp ${gsettings-desktop-schemas}/share/gsettings-schemas/*/glib-2.0/schemas/* $out/share/glib-2.0/schemas/
        test -f $out/share/glib-2.0/schemas/gschemas.compiled
      '')
    ];
  };
}
