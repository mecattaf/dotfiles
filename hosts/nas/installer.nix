{
  nixpkgs,
  system,
  overlays,
}:
nixpkgs.lib.nixosSystem {
  inherit system;
  modules = [
    (nixpkgs + "/nixos/modules/installer/cd-dvd/installation-cd-minimal.nix")
    {
      nixpkgs.overlays = overlays;
      nixpkgs.config.allowUnfree = true;
      networking.hostName = "nas-installer";
      services.openssh.enable = true;
      services.openssh.settings.PermitRootLogin = "prohibit-password";
      users.users.root.openssh.authorizedKeys.keys = [
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINwxGJ4IgTFfdMI+A2SDJO/E3jsZ7M/5McAioO87VX8Z tom@mesh-20260729"
      ];
      image.baseName = nixpkgs.lib.mkForce "nixos-nas-installer";
    }
  ];
}
