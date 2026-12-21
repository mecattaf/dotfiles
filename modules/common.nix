{
  pkgs,
  lib,
  config,
  ...
}:
# Device-agnostic layer — every host imports this. Use lib.mkDefault for
# anything a host or nixos-hardware module may override.
{
  imports = [
    ./fleet-hosts.nix
    ./fleet-role.nix
    ./fleet-transport.nix
    ./browser-trust.nix
    ./headless.nix # opt-in appliance profile without home-manager or desktop
    ./display.nix
    ./mesh.nix # SSH mesh trust (known_hosts + authorized_keys)
    ./secrets.nix # agenix secret delivery (gated by mySecrets.enable, default off)
    ./herdr-core.nix # the hc core's terminfo on the brain
    ./user-password.nix # tom's login password via agenix hashedPasswordFile (#54)
    ./rollback-offline.nix # network-free `rollback-offline` command (#106)
    ./fleet-status.nix # graded per-host collector; the fan-out view on the strix (#356)
    ./gc-retention.nix # nix.gc + keep-last-K-plus-booted generation retention (#133)
    ./gc-root-reaper.nix # daily reap of stale agent-session auto GC roots (#133)
    ./dotfiles-bootstrap.nix # ensure ~/mecattaf/dotfiles exists before the session
    ./artifacts.nix # myArtifacts options; serving plane is NAS-only (caddy-artifacts.nix)
    ./printing.nix # CUPS + Brother IPP/raw-text path (active fleet + future hosts)
    ./failure-surfacing.nix # OnFailure + coredump surfacing, fleet-wide — refs #134
    ./fleet-revision.nix # every closure records its flake revision (was in update-adopt.nix)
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

  # --- identity / base ---
  networking.networkmanager.enable = true;
  time.timeZone = lib.mkDefault "Europe/Paris";
  i18n.defaultLocale = lib.mkDefault "en_US.UTF-8";
  system.nixos.distroName = "bionix";
  boot.kernelPackages = lib.mkDefault pkgs.linuxPackages_latest;
  boot.loader.systemd-boot.enable = lib.mkDefault true;
  # #133 item 6: bound the boot menu to the same depth as the generation
  # retention in modules/gc-retention.nix (keep-last-3 + booted; Tom,
  # 2026-10-28: "cap nbr of saved versions on every machine to 3.").
  boot.loader.systemd-boot.configurationLimit = lib.mkDefault 3;
  boot.loader.efi.canTouchEfiVariables = lib.mkDefault true;
  # Many long-lived per-user watchers (persistent terminal sessions, file
  # watchers, dev tooling) exhaust the default 128 inotify instances; raise it.
  boot.kernel.sysctl."fs.inotify.max_user_instances" = 512;

  nix.settings = {
    experimental-features = [
      "nix-command"
      "flakes"
    ];
    auto-optimise-store = true;

    # Never fetch the global flake registry. Refs #106: leaving this at its
    # upstream default made EVERY nix invocation try
    # https://channels.nixos.org/flake-registry.json first — five retries against
    # `connect-timeout` below with no uplink, i.e. a guaranteed stall at exactly
    # the moment a box is already broken and you are trying to recover it.
    # Nothing on this fleet resolves a flakeref through the global registry;
    # every input is pinned in flake.lock.
    flake-registry = "";

    # Fleet-deploy hardening: a dead substituter (strix down, or a member
    # off-tailnet) must delay an unattended build by seconds, not hang it; and a
    # transfer that dies midway must fall back to building rather than fail closed.
    connect-timeout = 5;
    fallback = true;

    # Trusted Nix users (fleet-wide). Lets `tom` (via @wheel) copy unsigned store
    # paths and pass client-specified substituters — both of which the daemon
    # otherwise refuses for a non-trusted user ("lacks a
    # signature by a trusted key" / "you are not a trusted user"). Also what the
    # fleet binary cache (#42) needs to push/pull unsigned paths as tom.
    # Acceptable on this single-operator fleet: tom already has passwordless sudo.
    trusted-users = [
      "root"
      "@wheel"
    ];

    # numtide binary cache — serves the llm-agents.nix catalog (flake input) as
    # prebuilt binaries. Without it, installing the ~100-agent set would build
    # each from source; with it they're fetched. Key from the upstream flake's
    # nixConfig.
    # numtide → the llm-agents catalog; nix-amd-ai → prebuilt XRT/FastFlowLM for
    # the strix's NPU; hellas → its gfx1151/TheRock package graph. Both AMD
    # flakes keep their own nixpkgs/provider pins, so daemon-level cache trust —
    # NOT a flake-local nixConfig — is what avoids multi-hour source builds.
    extra-substituters = [
      "https://cache.numtide.com"
      "https://nix-amd-ai.cachix.org"
      "https://cache.hellas.ai"
    ];
    extra-trusted-public-keys = [
      "niks3.numtide.com-1:DTx8wZduET09hRmMtKdQDxNNthLQETkc/yaX7M4qK0g="
      "nix-amd-ai.cachix.org-1:F4OU4vw/lV2oiG6SBHZ+nqjl4EFJuqI4X9A7pvaBmhQ="
      "cache.hellas.ai-1:PYolh95U/Ms5fKE+NQTcNZUHyEv4QikaNocg9I9iy0g="
    ];
  };

  # #106 proposed also setting `nix.registry.nixpkgs.flake` and `nix.nixPath`
  # here. Deliberately NOT done: nixpkgs' own misc/nixpkgs-flake.nix already
  # pins both to `nixpkgs.flake.source` (mkDefault) for any flake-built system,
  # so `nixpkgs` as a flakeref and `<nixpkgs>` already resolve from the store
  # with no network. Redeclaring them here conflicts with those definitions and
  # would point the NAS — which evaluates from inputs.nixpkgs-stable, see
  # mkHost's hostNixpkgs — at the wrong nixpkgs. What is missing offline is only
  # the global registry fetch, disabled in nix.settings above.
  # None of this makes `nixos-rebuild --rollback` work: that needs
  # `<nixpkgs/nixos>` AND a resolvable `nixos-config`, which a pure-flake fleet
  # has no reason to provide. Use `rollback-offline` (modules/rollback-offline.nix).

  # `nix.gc` and system-generation retention live in ./gc-retention.nix — the
  # old `--delete-older-than 14d` was replaced with keep-last-K-plus-booted
  # (#133), which needs enough shell to be worth its own file.

  # --- user ---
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
    # Login shell is bash, fleet-wide — fish is a terminal UI choice (made
    # explicit at the kitty layer via `shell fish` in kitty.conf), not a
    # fleet execution substrate. `ssh <host> '<cmd>'` as tom used to be
    # parsed by fish: no error, no exit code, just wrong answers for `$PATH`
    # splatting, `export`, `VAR=x cmd`, heredocs, `[[ ]]`, arrays (#236).
    # deploy-rs and journal-upload ssh as root, whose shell was always bash —
    # unaffected by this. `bashInteractive` (not the minimal `bash`) so
    # readline/completion behave for the rare bare `ssh host` interactive
    # fallback session.
    shell = pkgs.bashInteractive;
    linger = true;
  };
  # Kept enabled: this is what holds fish in /etc/shells, vendor completions,
  # and the failure-surfacing interactiveShellInit hook (#236) — it's no
  # longer tom's login shell, but kitty.conf's `shell fish` still runs it for
  # every terminal window.
  programs.fish.enable = true;
  # tom's password is delivered declaratively by ./user-password.nix (#54), but
  # sudo stays passwordless on purpose: the mesh is key-only, unattended
  # deploy-rs activations and the nightly auto-upgrade sudo without a tty, and a
  # host whose secret delivery is off (the NAS) would otherwise have no root
  # path at all.
  security.sudo.wheelNeedsPassword = false;

  # Local recovery must work even when the greeter fails.
  services.getty.autologinUser = lib.mkDefault "tom";

  security.polkit.enable = true;
  services.avahi = {
    enable = true;
    nssmdns4 = true;
    # mkDefault: the NAS closes this itself (hosts/nas/discovery.nix opens
    # its own per-interface firewall zones instead).
    openFirewall = lib.mkDefault true;
  };
  services.resolved.settings.Resolve.MulticastDNS = false;
  services.fwupd.enable = true;

  # --- containers ---
  virtualisation.podman = {
    enable = true;
    dockerCompat = true;
  };

  # --- networking niceties ---
  services.openssh = {
    enable = true;
    startWhenNeeded = true;
  };
  # Tom, 2026-10-23/25: client, nas and strix-coordinator use official
  # tailscale.com; strix-worker is LAN-only. fleet-transport.nix owns the NAS
  # exit/subnet routing and each member's preferences.
  # Ordinary OpenSSH is retained; no fleet-wide Tailscale SSH or VNC door.
  services.resolved.enable = true;
  networking.firewall.enable = true;

  # --- coredumps: bounded, but generously (refs #133 item 5, #134) ---
  # 3.5G accumulated in 26 days with no bound at all. Cores are *evidence* in the
  # #133 taxonomy, not byproducts — a tight cap would have deleted the
  # tally-daemon SIGABRT burst that #134 is still investigating — so this is a
  # ceiling that stops unbounded growth rather than a retention policy. Default
  # compression (zstd) is kept; the option is `settings.Coredump`, not the
  # renamed-away `extraConfig`.
  systemd.coredump.settings.Coredump = {
    MaxUse = "10G";
    KeepFree = "20G";
  };

  # --- zram (cap at 8 GiB; bare enable would balloon on the 128 GB boxes) ---
  zramSwap = {
    enable = true;
    memoryMax = 8 * 1024 * 1024 * 1024;
  };

  # --- firmware / graphics base (per-device graphics in host files) ---
  hardware.enableRedistributableFirmware = true;
  hardware.graphics.enable = true;

  # --- fonts (the rule: maple-mono + jetbrains nerd + google-fonts + noto-emoji
  #     + sf-pro) ---
  # 2026-08-21 font sweep, amended same day: SF Pro survives by explicit
  # ruling ("it's too good to have") as the ONE Apple face — the GTK
  # interface font and Chrome's sans. Everything else Apple went:
  # sf-compact/sf-mono/ny uninstalled, sfmono-liga deleted outright (and
  # restored — see flake.nix). Maple Mono — already the kitty terminal face —
  # takes the monospace alias. Since 2026-09-15 sf-pro is pkgs/sf-pro.nix,
  # pinned to the fleet's NAS copy; the apple-fonts CDN input is tombstoned
  # in flake.nix. Any other Apple face would need the same treatment.
  fonts.packages = with pkgs; [
    maple-mono.NF
    nerd-fonts.jetbrains-mono
    google-fonts
    noto-fonts-color-emoji
    sf-pro # kept (2026-08-21 ruling "it's too good to have"); now the sans FALLBACK and the revert path
    sfmono-liga # kept: the previous terminal face and the revert path
    # 2026-09-17, pressed by pkgs/fontbuilder and pinned to the NAS M.2
    # (pkgs/anthropic-mono-nerd.nix, pkgs/anthropic-ui.nix).
    anthropic-mono-nerd # THE terminal face — named explicitly in kitty.conf
    anthropic-ui # Anthropic Sans/Serif + Anthropicons: GTK UI and browser generics
    # anthropic-webfonts is DELIBERATELY ABSENT. NixOS lists font packages in
    # /etc/fonts/conf.d/00-nixos-cache.conf by their STORE ROOT, so adding it
    # here would put share/webfonts into fontconfig's scan path. Measured
    # 2026-09-17 with exactly that config: fc-list returned the 2 TTFs AND all
    # 7 woff2 (68 pattern rows) from three levels down, and with the webfonts
    # dir scanned FIRST `fc-match "Anthropic Sans"` returned the .woff2 — so
    # the contention is real and depends only on directory order. It reaches
    # disk through home.packages instead (home/home.nix), where home-manager
    # scans only share/fonts and lib/X11/fonts.
  ];

  # Belt and braces for the line above: reject the webfonts by PATH and by
  # EXTENSION, so no future edit that drops anthropic-webfonts into
  # fonts.packages (or any other package that ships woff2 under a scanned
  # prefix) can put a compressed face into the font namespace.
  #
  # It must be a <glob> reject, not the pattern form NixOS uses for Type 1
  # (53-nixos-reject-type1.conf): `fc-scan %{fontformat}` on these .woff2 files
  # reads "TrueType", because FreeType decompresses WOFF2 transparently, so a
  # fontformat match never fires. Verified 2026-09-17: on a mixed tree fc-list
  # drops to exactly the 2 TTFs and `fc-match "Anthropic Sans:italic"` no
  # longer reaches the woff2. pkgs/fontbuilder/tests/fonts.conf carries the
  # same block.
  #
  # This lands as /etc/fonts/local.conf (indirect priority 51).
  fonts.fontconfig.localConf = ''
    <?xml version='1.0'?>
    <!DOCTYPE fontconfig SYSTEM 'urn:fontconfig:fonts.dtd'>
    <fontconfig>
      <selectfont>
        <rejectfont>
          <glob>*/share/webfonts/*</glob>
          <glob>*.woff2</glob>
          <glob>*.woff</glob>
        </rejectfont>
      </selectfont>
    </fontconfig>
  '';

  # Map the fontconfig generic aliases. Installing the fonts (above) is not
  # enough: apps that ask for the *generic* families — google-chrome's web
  # content (sans-serif/serif/monospace), plus most GTK/Qt fallbacks —
  # resolve through these aliases, which otherwise default to DejaVu. That
  # DejaVu fallback is the "weird font" Chrome renders with. SF Pro keeps
  # the sans alias (kept by ruling, see above); Source Serif 4 replaces
  # New York (2026-08-21 sweep) as the house print serif. monospace is
  # Liga SFMono — swept to Maple the same day on the false premise that no
  # terminal used it, and RESTORED hours later when the /proc maps of the
  # running kitty proved it WAS the terminal face (see the sfmono-liga
  # input comment in flake.nix); browser code blocks therefore match the
  # terminal, as they always silently did. Family names verified with
  # fc-scan/fc-list. NixOS appends its own DejaVu/Noto fallbacks after
  # these, so missing glyphs (CJK, symbols) still resolve.
  fonts.fontconfig.defaultFonts = {
    # 2026-09-17: the Anthropic suite takes all three generics. The outgoing
    # families stay as SECOND entries so a failed build degrades to the previous
    # rendering rather than to DejaVu. Family strings verified with fc-scan on
    # the built packages AND through kitty's own resolver (kitty +runpy ->
    # get_font_files), the check the 2026-08-21 incident lacked. "Anthropic
    # Sans" / "Anthropic Serif" are variable (wght+opsz) files; fc-match returns
    # their opsz=16 Text default, the right optical size for an 11-12 pt UI.
    sansSerif = [
      "Anthropic Sans"
      "SF Pro Display"
      "SF Pro Text"
    ];
    serif = [
      "Anthropic Serif"
      "Source Serif 4"
    ];
    monospace = [
      "AnthropicMono Nerd Font"
      "Liga SFMono Nerd Font"
    ];
    emoji = [ "Noto Color Emoji" ];
  };

  environment.sessionVariables = {
    EDITOR = "nvim";
    ESCDELAY = "0";
    MICRO_TRUECOLOR = "1";
  };

  # --- base system packages (the rest are user packages in home/) ---
  environment.systemPackages = with pkgs; [
    git
    neovim # Tom, 2026-10-12: "i ONLY use neovim (nvim)"; no vim, so no GVim entry
    age
    # sox provides `rec`/`play` — Claude Code's /voice records through sox on
    # Linux; without it voice input fails ("check your microphone").
    sox
  ];

  system.stateVersion = "26.05";
}
