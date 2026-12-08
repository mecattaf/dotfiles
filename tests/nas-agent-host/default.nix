{
  pkgs,
  lib,
  self,
}:
let
  c = self.nixosConfigurations.nas.config;
  h = c.home-manager.users.tom;
  client = self.nixosConfigurations.client.config.home-manager.users.tom;
  # Inspect the actual production profiles after the rename stack lands.
  compute = self.nixosConfigurations.strix-coordinator.config;
  nonBrainConfigs = map (name: self.nixosConfigurations.${name}.config) [
    "strix-coordinator"
    "strix-worker"
    "client"
  ];
  dshPackages = home: builtins.filter (p: lib.getName p == "dsh") home.home.packages;
  recipients = import ../../secrets.nix;
  registry = import ../../modules/mesh-registry.nix;
  toNas = [
    "ssh-user-key"
    "tom-password-hash"
    "gh-hosts"
    "wrangler-config"
    "cloudflare-api-token"
    "codex-auth"
    "navidrome-credentials"
    "immich-api-key"
    "soundcloud-cookies"
    "youtube-music-cookies"
    "huggingface-token"
    "openrouter-token"
    "printer-admin"
    "atticd-server-token"
    "substrate-floor-token"
    "substrate-link-token-strix"
  ];
  helperNames = cfg: builtins.attrNames cfg.home.file.".local/bin".source.passthru.entries;
in
assert
  c.myFleet.roles == [
    "router"
    "brain"
  ];
assert c.users.users.tom.linger;
assert c.zramSwap.memoryMax == 10 * 1024 * 1024 * 1024;
assert
  c.boot.kernelPackages.kernel.version
  == self.nixosConfigurations.strix-coordinator.config.boot.kernelPackages.kernel.version;
assert h.home.enableNixpkgsReleaseCheck;
assert h.home.version.release == "26.05";
assert !h.rawDotfiles.inStore;
assert h.rawDotfiles.repoDir == "/home/tom/mecattaf/dotfiles";
# dsh follows the NAS brain; the retired QwenCloud key is absent everywhere.
assert h.programs.dsh.enable;
assert map (p: p.qwenKeyFile or null) (dshPackages h) == [ null ];
assert !(c.age.secrets ? qwencloud-token);
assert !(recipients ? "secrets/qwencloud-token.age");
assert h.home.file ? ".agents/AGENTS.md";
assert builtins.all (
  cfg:
  let
    home = cfg.home-manager.users.tom;
  in
  !home.programs.dsh.enable
  && dshPackages home == [ ]
  && !(home.home.file ? ".agents/AGENTS.md")
  && !(cfg.age.secrets ? qwencloud-token)
) nonBrainConfigs;
assert !h.gtk.enable && !h.programs.obs-studio.enable;
assert !(h.xdg.configFile ? "sway-local.conf");
assert !(h.systemd.user.services ? vicinae);
assert !builtins.any (p: lib.getName p == "call-diarize") h.home.packages;
# Herdr v1's server is gone; the terminal runtime is the declared hc core,
# which keeps the same switch and OOM stance (no ManagedOOMPreference on
# purpose: home/herdr-core.nix).
assert !(h.systemd.user.services ? herdr);
assert h.systemd.user.services.hc-core.Unit.X-SwitchMethod == "keep-old";
assert h.systemd.user.services.hc-core.Service.OOMPolicy == "continue";
assert !(h.systemd.user.services.hc-core.Unit ? PartOf);
assert c.systemd.services."user@".serviceConfig.ManagedOOMPreference == "omit";
assert builtins.all
  (
    name:
    c.systemd.services.${name}.serviceConfig.OOMScoreAdjust == -900
    && c.systemd.services.${name}.serviceConfig ? MemoryMin
  )
  [
    "dnsmasq"
    "adguardhome"
    "tailscaled"
    "sshd@"
  ];
assert c.services.openssh.startWhenNeeded;
assert !(c.systemd.services ? sshd);
# herdr-web-ui left with Herdr v1 (R-T10): no user unit, no system Serve
# unit, no option, and the tailnet :443 is closed.
assert !(c.systemd.services ? herdr-web-ui-serve);
assert !(h.systemd.user.services ? herdr-web-ui);
assert !(c.services ? herdr-web-ui);
assert !(builtins.elem "tailscale0" c.networking.firewall.trustedInterfaces);
assert
  lib.sort builtins.lessThan c.networking.firewall.interfaces.tailscale0.allowedTCPPorts == [
    22
    53
    80
    2283
    4533
    8790
    32400
  ];
assert lib.hasInfix "10.42.0.16 tcp dport 22 accept" c.networking.firewall.extraInputRules;
# Atuin retired completely from active fleet configuration (2026-12-03).
# Existing history data is deliberately not deleted by activation.
assert builtins.all
  (
    name:
    let
      cfg = self.nixosConfigurations.${name}.config;
      home = cfg.home-manager.users.tom;
    in
    !cfg.services.atuin.enable
    && !home.programs.atuin.enable
    && !(cfg.age.secrets ? atuin-key)
    && !(builtins.any (
      p:
      builtins.elem (lib.getName p) [
        "atuin"
        "atuin-server"
        "starship"
      ]
    ) home.home.packages)
    && !(lib.hasInfix "/.local/share/atuin/key" cfg.system.userActivationScripts.script)
  )
  [
    "nas"
    "client"
    "strix-coordinator"
    "strix-worker"
  ];
# Huion is dormant: the implementation remains, but no capture or upload
# service, hardware trigger or patched Bluetooth package is activated.
assert !self.nixosConfigurations.client.config.myHuion.enable;
assert !(self.nixosConfigurations.client.config.systemd.services ? huion-sync);
assert !(self.nixosConfigurations.client.config.systemd.services ? huion-push);
assert
  !(lib.hasInfix "huion-sync.service" self.nixosConfigurations.client.config.services.udev.extraRules);
assert builtins.pathExists ../../hosts/client/huion.nix;
assert !(c.systemd.user.services ? substrate-puller);
assert !(c.systemd.user.services ? substrate-pusher);
assert !(c.age.secrets ? substrate-floor-token);
assert h.home.file ? ".local/state/agency/crm/node";
assert
  toString h.home.file.".local/bin".source == toString (h.lib.rawDotfiles.link "dot_local/bin");
assert builtins.all (name: !(builtins.elem name (helperNames client))) [
  "mail"
  "crm"
  "project"
];
assert builtins.all (name: !(builtins.elem name (helperNames compute.home-manager.users.tom))) [
  "mail"
  "crm"
  "project"
];
assert c.systemd.services."user@".overrideStrategy == "asDropin";
assert !(client.home.file ? ".local/state/agency/crm/node");
# Communications (home/communications.nix): the user unit and the CLI root
# on the brain only, blobs on the HDD subvolume the NAS declares, and no timer.
assert h.services.communications.enable;
assert h.services.communications.blobRoot == "/mnt/nas/communications";
assert h.services.communications.blobMount == "/mnt/nas";
assert h.systemd.user.services ? communications;
assert !(h.systemd.user.timers ? communications);
assert h.home.file ? ".local/state/agency/communications/cli";
assert builtins.elem "v /mnt/nas/communications 0700 tom users -" c.systemd.tmpfiles.rules;
assert builtins.all (
  cfg: !(cfg.home-manager.users.tom.systemd.user.services ? communications)
) nonBrainConfigs;
assert !(client.home.file ? ".local/state/agency/communications/cli");
# The agency core (home/agency.nix): the command and its user unit on the
# brain only, running the pinned package with no arguments.
assert builtins.any (p: lib.getName p == "agency") h.home.packages;
assert h.systemd.user.services ? agency-core;
assert
  lib.toList h.systemd.user.services.agency-core.Service.ExecStart == [
    "${lib.findFirst (p: lib.getName p == "agency") null h.home.packages}/bin/agency"
  ];
assert h.systemd.user.services.agency-core.Install.WantedBy == [ "default.target" ];
assert
  h.systemd.user.services.agency-core.Service.UnsetEnvironment
  == h.systemd.user.services.hc-core.Service.UnsetEnvironment;
assert builtins.all (
  cfg:
  !(cfg.home-manager.users.tom.systemd.user.services ? agency-core)
  && !(builtins.any (p: lib.getName p == "agency") cfg.home-manager.users.tom.home.packages)
) nonBrainConfigs;
assert builtins.all (name: h.home.file ? ${name}) [
  ".claude/skills"
  ".claude-work/skills"
];
# The retired dotfiles crm skill: its source is gone and activation removes
# only its old checkout links from the frozen seat roots.
assert !(builtins.pathExists ../../home/dot_claude/skills/crm);
assert lib.hasInfix "/home/dot_claude/skills/crm" h.home.activation.retireCrmSkillLinks.data;
# The seat skill roots stay frozen (hosts/nas/default.nix); the scheduled skill
# is the one link added inside each, into the checkout like every raw dotfile.
assert builtins.all (seat: !h.home.file."${seat}/skills".enable) [
  ".agents"
  ".claude"
  ".claude-work"
];
assert builtins.all
  (
    seat:
    h.home.file."${seat}/skills/scheduled".enable
    &&
      toString h.home.file."${seat}/skills/scheduled".source
      == toString (h.lib.rawDotfiles.link "dot_claude/skills/scheduled")
  )
  [
    ".claude"
    ".claude-work"
  ];
assert builtins.all (name: c.age.secrets ? ${name}) [
  "ssh-user-key"
  "tom-password-hash"
  "codex-auth"
];
assert builtins.all (name: name == "gufo-tp2-control-token") (
  builtins.attrNames compute.age.secrets
);
assert builtins.all (
  name: builtins.elem registry.nas.hostKey recipients."secrets/${name}.age".publicKeys
) toNas;
assert builtins.all (r: !(builtins.elem registry.strix-coordinator.hostKey r.publicKeys)) (
  builtins.attrValues (builtins.removeAttrs recipients [ "secrets/gufo-tp2-control-token.age" ])
);
# The generation itself: each seat root holds exactly the scheduled link,
# which resolves into the checkout, and .agents/skills is not in it at all.
pkgs.runCommand "nas-agent-host" { files = h.home-files; } ''
  for seat in .claude .claude-work; do
    test "$(ls -A "$files/$seat/skills")" = scheduled
    hop=$(readlink "$files/$seat/skills/scheduled")
    test "$(readlink "$hop")" = ${lib.escapeShellArg "${h.rawDotfiles.repoDir}/home/dot_claude/skills/scheduled"}
  done
  test ! -e "$files/.agents/skills"
  touch "$out"
''
