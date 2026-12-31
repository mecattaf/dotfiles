{
  pkgs,
  lib,
  self,
}:
let
  nas = self.nixosConfigurations.nas.config;
  client = self.nixosConfigurations.client.config;
  coordinator = self.nixosConfigurations.strix-coordinator.config;
  worker = self.nixosConfigurations.strix-worker.config;
  # Tom, 2026-10-25 ("default vanilla, make it work"): the NAS is the only
  # exit node, nobody selects it, the coordinator keeps its own login as the
  # recovery box, and the worker is not on the tailnet.
  consumers = [
    client
    coordinator
  ];
  ps4 = self.nixosConfigurations.ps4-dummy.config;
  members = [ nas ] ++ consumers;
  flags = c: c.services.tailscale.extraSetFlags;
  # Every compute host in service builds for the NAS; a dormant one does not.
  targets = lib.filter (name: nas.myFleet.active name) [
    "strix-coordinator"
    "strix-worker"
  ];
in
# The staged PS4 gets its own official identity without making it a mandatory
# online peer of the existing fleet before attended enrollment.
assert ps4.myFleetTransport.enable && ps4.services.tailscale.enable;
assert builtins.elem "--hostname=ps4-dummy" (flags ps4);
assert builtins.elem "--accept-routes=false" (flags ps4);
assert builtins.elem "--accept-dns=false" (flags ps4);
assert builtins.elem "--ssh=false" (flags ps4);
assert builtins.elem "--exit-node=" (flags ps4);
assert (import ../../modules/mesh-registry.nix).ps4-dummy.dormant;
# The NAS is the only subnet router and exit node, and routes through nobody.
assert nas.myFleetTransport.enable;
assert builtins.elem "--advertise-exit-node" (flags nas);
assert builtins.elem "--advertise-routes=${(import ../../lib/lan.nix).subnet}" (flags nas);
assert !builtins.any (lib.hasPrefix "--exit-node=") (flags nas);
assert builtins.all (
  c:
  c.myFleetTransport.enable
  && c.services.tailscale.enable
  && c.services.tailscale.useRoutingFeatures == "client"
  # Every consumer clears any exit node and selects none.
  && builtins.elem "--exit-node=" (flags c)
  && !builtins.any (
    f:
    (lib.hasPrefix "--exit-node=" f && f != "--exit-node=")
    || lib.hasPrefix "--exit-node-allow-lan-access" f
  ) (flags c)
  && !builtins.any (lib.hasPrefix "--advertise-") (flags c)
) consumers;
# The roaming Zenbook: the NAS subnet route and MagicDNS, as Tailscale defaults.
assert builtins.elem "--accept-routes=true" (flags client);
assert builtins.elem "--accept-dns=true" (flags client);
# The recovery coordinator depends on nothing the NAS advertises.
assert builtins.elem "--accept-routes=false" (flags coordinator);
# The worker is LAN-only.
assert !worker.services.tailscale.enable;
# Applying static preferences must not wait for another host or enrollment.
# Native NixOS ordering supplies the local daemon before the oneshot runs.
assert builtins.all (
  c:
  let
    unit = c.systemd.services.tailscaled-set;
  in
  builtins.elem "tailscaled.service" unit.after
  && builtins.elem "tailscaled.service" unit.wants
  && unit.serviceConfig.Type == "oneshot"
  && (unit.serviceConfig.ExecStartPre or [ ]) == [ ]
) members;
assert builtins.all (
  c:
  c.services.tailscale.extraUpFlags == c.services.tailscale.extraSetFlags
  && c.services.tailscale.authKeyFile == null
  && builtins.elem "--ssh=false" (flags c)
) members;
# The NAS serves the DNS that MagicDNS would replace.
assert builtins.all (c: builtins.elem "--accept-dns=false" (flags c)) [
  nas
  coordinator
];
# The NAS never builds: every compute host in service builds for it, over a
# pinned host key.
assert nas.nix.distributedBuilds && nas.nix.settings.max-jobs == 0;
assert map (b: b.hostName) nas.nix.buildMachines == targets;
assert lib.hasInfix "StrictHostKeyChecking yes" nas.programs.ssh.extraConfig;
pkgs.runCommand "fleet-agent-transport" { nativeBuildInputs = [ pkgs.python3 ]; } ''
  export PYTHONDONTWRITEBYTECODE=1
  python3 ${./test_transport.py} ${../../pkgs/fleet-exec/fleet_exec.py} ${../../pkgs/fleet-transport/check.py}
  touch "$out"
''
