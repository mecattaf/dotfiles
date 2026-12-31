{
  config,
  lib,
  pkgs,
  ...
}:
# ─── fleet-status: the graded per-host collector, and the fan-out view ──────
#
# Issue #356, 2026-09-13. Every host gets `fleet-status-collect` plus
# /etc/fleet-status/profile.json, which says what that host is EXPECTED to
# have. The profile is what separates `missing-by-design` from `unknown`:
# a brain with Home Manager expects a user manager, including the NAS.
# Each brain also gets `fleet-status` and
# /etc/fleet-status/hosts.json, and it fans the collector out as
# `ssh root@<name>` over the mesh (modules/mesh.nix already authorizes tom's
# key for root on every host). Nothing here runs unless someone asks.
#
# Roles come from the configuration, not from hostnames, so a moved service
# moves its facts with it:
#   gufo    services.gufo.enable            → llama-swap/gufo-llm*, /running, /v1/models
# The profile NAME is still per host, because it names the expectation set in
# the terminal view. An unlisted hostname fails evaluation instead of quietly
# shipping as "unprofiled".
let
  host = config.networking.hostName;

  profileNames = {
    strix-coordinator = "strix-compute";
    strix-worker = "strix-compute";

    ps4-dummy = "ps4-inference";
    nas = "appliance";
    client = "thin-client";
  };

  # The fan-out order is the reading order of the view: the desk first, then
  # the inference box, the appliance and the laptop, which may be asleep.
  # A dormant host (modules/mesh-registry.nix) is left out of the view.
  order = lib.filter config.myFleet.active [
    "strix-coordinator"
    "strix-worker"
    "ps4-dummy"

    "nas"
    "client"
  ];

  registry = import ./mesh-registry.nix;

  enabled = name: config.services.${name}.enable or false;

  roles = lib.optional (enabled "gufo") "gufo";

  profile = {
    name = profileNames.${host} or "unprofiled";
    # The user manager is expected wherever Home Manager gives tom a session.
    # The NAS uses its own release-26.11 Home Manager input.
    user_manager = config ? home-manager;
    inherit roles;
    gufo_port = config.services.gufo.port or 8731;
    # Declared mounts are checked against the live mount table.
    # noauto/automount mounts may legitimately be absent.
    mounts = lib.mapAttrsToList (_: fs: {
      mountpoint = fs.mountPoint;
      on_demand = lib.elem "noauto" fs.options || lib.elem "x-systemd.automount" fs.options;
    }) config.fileSystems;
  };

  hosts = map (name: {
    inherit name;
    profile = profileNames.${name};
    target = "root@${builtins.head registry.${name}.aliases}";
    # Every node, the strix included, is collected as root over ssh.
    # A local run as tom cannot read root-only state, and it would grade
    # the strix through a different code path (no runuser) than the other
    # three.
    # tom → root@strix is authorized by the mesh (MEASURED 2026-09-13:
    # `ssh -o BatchMode=yes root@strix id -u` → 0). If the strix's
    # sshd is broken, the view reads it UNREACHABLE, which is the truth.
    transport = "ssh";
  }) order;

  collectOnly = pkgs.runCommand "fleet-status-collect" { } ''
    mkdir -p "$out/bin"
    ln -s ${pkgs.fleet-status}/bin/fleet-status-collect "$out/bin/fleet-status-collect"
  '';

  isDashboard = config.myFleet.has "brain";
in
{
  config = {
    assertions = [
      {
        assertion = profileNames ? ${host};
        message = "modules/fleet-status.nix: host `${host}` has no fleet-status profile; add it to profileNames.";
      }
      {
        assertion = lib.all (n: registry ? ${n}) order;
        message = "modules/fleet-status.nix: every fan-out host must be in modules/mesh-registry.nix.";
      }
    ];

    environment.etc."fleet-status/profile.json".text = builtins.toJSON profile;
    environment.etc."fleet-status/hosts.json" = lib.mkIf isDashboard {
      text = builtins.toJSON hosts;
    };
    environment.systemPackages = [ (if isDashboard then pkgs.fleet-status else collectOnly) ];
  };
}
