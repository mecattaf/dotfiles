{
  pkgs,
  self,
  lib,
}:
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

  fleet-status = pkgs.runCommand "fleet-status" { nativeBuildInputs = [ pkgs.python3 ]; } ''
    set -euo pipefail
    export HOME="$TMPDIR/home"
    export PYTHONDONTWRITEBYTECODE=1
    export LOCAL_MODEL_ENDPOINT=${(import ../lib/local-model.nix).endpoint}
    export FLEET_STATUS_PY=${pkgs.fleet-status}/share/fleet-status/fleet_status.py
    export FLEET_STATUS_OBSERVER_PY=${pkgs.fleet-status}/share/fleet-status/observer.py
    mkdir -p "$HOME"
    python3 -m unittest discover -s ${../tests/fleet-status} -p 'test_*.py' -v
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
