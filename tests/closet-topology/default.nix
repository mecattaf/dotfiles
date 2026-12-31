{
  pkgs,
  lib,
  self,
}:
let
  configs = lib.mapAttrs (_: host: host.config) self.nixosConfigurations;
  s = configs.strix-coordinator;
  w = configs.strix-worker;
  n = configs.nas;
  c = configs.client;
  lan = import ../../lib/lan.nix;
  registry = import ../../modules/mesh-registry.nix;
  settings = builtins.fromJSON (builtins.readFile ../../home/dot_claude/settings.json);
  wifi = c.networking.networkmanager.ensureProfiles.profiles;
  wired = host: host.networking.networkmanager.ensureProfiles.profiles.lan;

  recipients = import ../../secrets.nix;
  ruleOf = secret: recipients.${lib.removePrefix "${self}/" (toString secret.file)};
  # Every value of `attr` over all hosts, for a uniqueness test.
  unique = values: lib.allUnique (lib.filter (value: value != null) values);
  disks = lib.concatMap (host: lib.attrValues host.disko.devices.disk) (lib.attrValues configs);
in
# A full ESP stops the next boot entry: 3 generations everywhere (#639).
assert lib.all (host: host.boot.loader.systemd-boot.configurationLimit == 3) [
  s
  w
  n
  c
];
# A compute host holds its address itself and the NAS reserves the same one, so
# neither side can drift from the registry.
assert lib.all
  (
    name:
    (wired configs.${name}).ipv4.address1 == "${registry.${name}.address}/24"
    && lib.any (lib.hasSuffix ",${name},${registry.${name}.address}") n.services.dnsmasq.settings.dhcp-host
  )
  [
    "strix-coordinator"
    "strix-worker"
  ];
# With accepted Tailscale routes the LAN resolved through tailscale0 (table 52)
# and the coordinator lost it on 2026-10-25. Every LAN profile keeps the rule.
assert lib.hasInfix " to ${lan.subnet} " wifi.thomas-6ghz.ipv4.routing-rule1;
assert lib.all (profile: profile.ipv4.routing-rule1 == wifi.thomas-6ghz.ipv4.routing-rule1) [
  wifi.thomas-6ghz-direct
  (wired s)
  (wired w)
];
# D-55: the Zenbook's internet never depends on the NAS. Its second Wi-Fi rung
# goes through the BE550 and is only the fallback.
assert wifi.thomas-6ghz-direct.ipv4.gateway == lan.be550;
assert
  wifi.thomas-6ghz-direct.connection.autoconnect-priority
  < wifi.thomas-6ghz.connection.autoconnect-priority;
# Immich and its machine learning run on different hosts and must match.
assert s.services.immich.package.version == n.services.immich.package.version;
# Claude Code deletes transcripts older than this.
assert settings.cleanupPeriodDays >= 365;

# Each host can decrypt every secret it declares, no compute key opens anything
# but the Gufo control token, and no rule has an empty key.
assert lib.all (
  name:
  lib.all (secret: lib.elem registry.${name}.hostKey (ruleOf secret).publicKeys) (
    lib.attrValues configs.${name}.age.secrets
  )
) (lib.attrNames configs);
assert lib.all (
  rule:
  !(lib.elem registry.strix-coordinator.hostKey rule.publicKeys)
  && !(lib.elem registry.strix-worker.hostKey rule.publicKeys)
) (lib.attrValues (removeAttrs recipients [ "secrets/gufo-tp2-control-token.age" ]));
assert lib.all (rule: !(lib.elem "" rule.publicKeys)) (lib.attrValues recipients);

# disko formats what it names: no two hosts may name the same disk or partition,
# and none may name the NAS's live 1 TB SSD, which no disko layout holds.
assert unique (map (disk: disk.device) disks ++ [ n.myNas.homeDisk.device ]);
assert unique (
  lib.concatMap (
    disk: map (partition: partition.uuid or null) (lib.attrValues (disk.content.partitions or { }))
  ) disks
);
pkgs.runCommand "closet-topology" {
  # Building this check builds the ladder script, and writeShellApplication
  # runs shellcheck on it.
  wifiLadder = lib.filter (p: (p.name or "") == "wifi-ladder") c.environment.systemPackages;
} ''touch "$out"''
