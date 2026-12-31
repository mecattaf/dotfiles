{
  pkgs,
  lib,
  ...
}:
{
  imports = [
    ./fonts.nix
    ./fleet-hosts.nix
    ./fleet-role.nix
    ./fleet-transport.nix
    ./browser-trust.nix
    ./headless.nix
    ./display.nix
    ./mesh.nix
    ./secrets.nix
    ./herdr-core.nix
    ./user-password.nix
    ./rollback-offline.nix
    ./fleet-status.nix
    ./gc-retention.nix
    ./gc-root-reaper.nix
    ./dotfiles-bootstrap.nix
    ./printing.nix
    ./failure-surfacing.nix
    ./fleet-revision.nix
  ];

  myFailureSurfacing = {
    # Chrome renderer crashes (SIGILL/SIGTRAP bursts, seen across chrome 150
    # and 151) recover through Chrome's own crash handling; each dump rewrote
    # the coredump marker and kept the failure channel permanently red.
    coredumpExcludeComms = [ "chrome" ];
  };

  # Raw helpers, system/user services and SSH login shells share one endpoint.
  environment.variables.LOCAL_MODEL_ENDPOINT = (import ../lib/local-model.nix).endpoint;
  environment.etc."local-model.json".text = builtins.toJSON (import ../lib/local-model.nix);
  systemd.globalEnvironment.LOCAL_MODEL_ENDPOINT = (import ../lib/local-model.nix).endpoint;

  networking.networkmanager.enable = true;
  time.timeZone = lib.mkDefault "Europe/Paris";
  i18n.defaultLocale = lib.mkDefault "en_US.UTF-8";
  system.nixos.distroName = "bionix";
  boot.kernelPackages = lib.mkDefault pkgs.linuxPackages_latest;
  boot.loader.systemd-boot.enable = lib.mkDefault true;
  boot.loader.efi.canTouchEfiVariables = lib.mkDefault true;
  # Many long-lived per-user watchers (persistent terminal sessions, file
  # watchers, dev tooling) exhaust the default 128 inotify instances; raise it.
  boot.kernel.sysctl."fs.inotify.max_user_instances" = 512;

  # systemd's own tmp.conf without its 10 and 30 day ages: nothing cleans /tmp
  # or /var/tmp by age (Tom, 2026-12-31).
  environment.etc."tmpfiles.d/tmp.conf".text = ''
    q /tmp 1777 root root -
    q /var/tmp 1777 root root -
    R! /tmp/systemd-private-*
    R! /var/tmp/systemd-private-*
  '';

  nix.settings = {
    experimental-features = [
      "nix-command"
      "flakes"
    ];
    auto-optimise-store = true;

    # Offline recovery must not consult the global registry.
    flake-registry = "";

    connect-timeout = 5;
    fallback = true;

    # Wheel already has passwordless sudo and copies locally built closures.
    trusted-users = [
      "root"
      "@wheel"
    ];

    extra-substituters = [
      # Below cache.nixos.org (40): numtide only fills in the agent CLIs.
      "https://cache.numtide.com?priority=50"
      "https://nix-amd-ai.cachix.org"
      "https://cache.hellas.ai"
      "https://gufo.cachix.org"
    ];
    extra-trusted-public-keys = [
      "niks3.numtide.com-1:DTx8wZduET09hRmMtKdQDxNNthLQETkc/yaX7M4qK0g="
      "nix-amd-ai.cachix.org-1:F4OU4vw/lV2oiG6SBHZ+nqjl4EFJuqI4X9A7pvaBmhQ="
      "cache.hellas.ai-1:PYolh95U/Ms5fKE+NQTcNZUHyEv4QikaNocg9I9iy0g="
      "gufo.cachix.org-1:rfZe3n4lHINgyoACKzs5EthIZmBNvEyCCtufUpth0PE="
    ];
  };

  users.users.tom = {
    isNormalUser = true;
    description = "tom";
    extraGroups = [
      "wheel"
      "video"
      "input"
      "render"
      "networkmanager"
    ];
    # SSH commands rely on Bash syntax. Kitty chooses Fish interactively.
    shell = pkgs.bashInteractive;
    linger = true;
  };
  programs.fish.enable = true;
  # Key-only maintenance over SSH must work without a TTY.
  security.sudo.wheelNeedsPassword = false;

  # Local recovery must work even when the greeter fails.
  services.getty.autologinUser = lib.mkDefault "tom";

  services.avahi = {
    enable = true;
    nssmdns4 = true;
    # mkDefault: the NAS closes this itself (hosts/nas/discovery.nix opens
    # its own per-interface firewall zones instead).
    openFirewall = lib.mkDefault true;
  };
  services.resolved.settings.Resolve.MulticastDNS = false;
  services.fwupd.enable = true;

  virtualisation.podman = {
    enable = true;
    dockerCompat = true;
  };

  services.openssh = {
    enable = true;
    startWhenNeeded = true;
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
    };
  };
  services.resolved.enable = true;
  networking.firewall.enable = true;

  # Keep enough evidence to investigate crash bursts while bounding disk use.
  systemd.coredump.settings.Coredump = {
    MaxUse = "10G";
    KeepFree = "20G";
  };

  zramSwap = {
    enable = true;
    memoryMax = 8 * 1024 * 1024 * 1024;
  };

  hardware.enableRedistributableFirmware = true;
  hardware.graphics.enable = true;

  environment.sessionVariables = {
    EDITOR = "nvim";
    ESCDELAY = "0";
    MICRO_TRUECOLOR = "1";
  };

  environment.systemPackages = with pkgs; [
    git
    neovim
    age
    sox
  ];

  system.stateVersion = "26.05";
}
