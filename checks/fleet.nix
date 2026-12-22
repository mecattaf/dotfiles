{
  pkgs,
  self,
  lib,
}:
let
  # Exercise the brain role on compute without changing a host.
  agentProbe =
    (self.nixosConfigurations.strix-coordinator.extendModules {
      modules = [
        {
          myFleet.roles = lib.mkForce [
            "brain"
            "compute"
          ];
        }
      ];
    }).config;
in
{
  ps4-installer = import ../tests/ps4-installer { inherit pkgs; };

  ps4-host = import ../tests/ps4-host { inherit pkgs self; };

  fleet-agent-transport = import ../tests/fleet-agent-transport {
    inherit pkgs self lib;
  };

  fleet-roles = import ../tests/fleet-roles {
    inherit pkgs self lib;
  };

  closet-topology = import ../tests/closet-topology {
    inherit pkgs self lib;
  };

  strix-home-prune =
    pkgs.runCommand "strix-home-prune"
      {
        nativeBuildInputs = [ pkgs.python3 ];
        HOME_PRUNE_EXEC =
          self.nixosConfigurations.strix-coordinator.config.systemd.services.home-prune.serviceConfig.ExecStart;
      }
      ''
        python3 ${../tests/strix-home-prune/test_home_prune.py}
        touch "$out"
      '';

  strix-reachability =
    pkgs.runCommand "strix-reachability"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.bash
          pkgs.jq
        ];
        SENSOR = pkgs.writeText "strix-reachability-sensor" self.nixosConfigurations.client.config.myTripwire.strix-reachability.sensor;
      }
      ''
        python3 ${../tests/strix-reachability/test_sensor.py}
        touch "$out"
      '';

  fleet-status =
    let
      etc = host: self.nixosConfigurations.${host}.config.environment.etc;
      profile = host: builtins.fromJSON (etc host)."fleet-status/profile.json".text;
      hostsJson = builtins.fromJSON agentProbe.environment.etc."fleet-status/hosts.json".text;
    in
    assert (profile "strix-coordinator").name == "strix-compute";
    assert
      (profile "strix-coordinator").roles == [
        "gufo"
      ];

    assert (profile "nas").name == "appliance";
    assert (profile "nas").user_manager;
    assert (profile "nas").roles == [ ];
    assert (profile "client").name == "thin-client";
    assert (profile "client").user_manager;
    assert builtins.all (h: h.transport == "ssh") hostsJson;
    assert self.nixosConfigurations.nas.config.services.fleet-status.observer.enable;
    assert !self.nixosConfigurations.strix-coordinator.config.services.fleet-status.observer.enable;
    assert !self.nixosConfigurations.client.config.services.fleet-status.observer.enable;
    pkgs.runCommand "fleet-status" { nativeBuildInputs = [ pkgs.python3 ]; } ''
      set -euo pipefail
      export HOME="$TMPDIR/home"
      export PYTHONDONTWRITEBYTECODE=1
        export LOCAL_MODEL_ENDPOINT=${(import ../lib/local-model.nix).endpoint}
      export FLEET_STATUS_PY=${pkgs.fleet-status}/share/fleet-status/fleet_status.py
      export FLEET_STATUS_OBSERVER_PY=${pkgs.fleet-status}/share/fleet-status/observer.py
      export FLEET_STATUS_OBSERVER_CONFIG=${
        agentProbe.environment.etc."fleet-status/observer.json".source
      }
      python3 -c 'import json, os; c=json.load(open(os.environ["FLEET_STATUS_OBSERVER_CONFIG"])); assert all(x > 0 for x in c["intervals"].values()); assert "--no-spend" in c["seatsCommand"]'
      mkdir -p "$HOME"
      python3 -m unittest discover -s ${../tests/fleet-status} -p 'test_*.py' -v
      touch "$out"
    '';

  no-qmd =
    let
      homeConfig = agentProbe.home-manager.users.tom;
    in
    assert builtins.all (
      p:
      let
        name = lib.getName p;
      in
      name != "qmd"
      && (name != "llm-agents-selected" || builtins.all (agent: lib.getName agent != "qmd") p.paths)
    ) homeConfig.home.packages;
    pkgs.runCommand "no-qmd" { } ''
      touch "$out"
    '';

  failure-marker-reconcile =
    pkgs.runCommand "failure-marker-reconcile"
      {
        nativeBuildInputs = [
          pkgs.bash
          pkgs.coreutils
          pkgs.util-linux
        ];
        FAILURE_MARKER_RECONCILER = ../modules/failure-marker-reconcile.sh;
      }
      ''
        bash ${../tests/failure-marker-reconcile.sh}
        touch "$out"
      '';

  failure-marker-report =
    pkgs.runCommand "failure-marker-report"
      {
        nativeBuildInputs = [
          pkgs.bash
          pkgs.coreutils
          pkgs.gawk
          pkgs.gnugrep
          pkgs.jq
          pkgs.util-linux
        ];
        FAILURE_MARKER_REPORTER = ../modules/failure-marker-report.sh;
        JOURNAL_SENSOR = ../modules/tripwire-journal-sensor.sh;
      }
      ''
        bash ${../tests/failure-marker-report.sh}
        touch "$out"
      '';
}
//
  lib.mapAttrs' (name: host: lib.nameValuePair "system-${name}" host.config.system.build.toplevel)
    (
      lib.filterAttrs (
        name: host: host.config.boot.kernel.enable && host.config.myFleet.active name
      ) self.nixosConfigurations
    )
