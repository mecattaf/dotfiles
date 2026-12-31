{
  pkgs,
  self,
  lib,
}:
{
  print-paper =
    pkgs.runCommand "print-paper"
      {
        nativeBuildInputs = [ pkgs.python3 ];
      }
      ''
        set -euo pipefail

        export HOME="$TMPDIR/home"
        export PYTHONDONTWRITEBYTECODE=1
        export LOCAL_MODEL_ENDPOINT=${(import ../lib/local-model.nix).endpoint}
        export PRINT_AUTO_SCRIPT=${../pkgs/paper-render/scripts/print-auto.py}
        export PRINT_PAPER_SCRIPT=${../pkgs/paper-render/scripts/print-paper.py}
        export PRINT_SCRIPTS_README=${../pkgs/paper-render/scripts/README.md}
        export PYTHONPATH=${../lib/python}
        export PAPER_DAEMON_SCRIPT=${../pkgs/paper-daemon/paper-daemon.py}
        export PAPER_JOBS_TEST_FILE=${../pkgs/paper-daemon/get-jobs.test}
        export PAPER_PRINTER_TEST_FILE=${../pkgs/paper-daemon/printer-state.test}
        export PAPER_RENDER_BRIDGE=${../pkgs/paper-daemon/render-remote.py}
        export HOME_PRINTING_SCRIPT=${../hosts/client/home-printing.sh}
        mkdir -p "$HOME"

        python3 -m unittest discover \
          -s ${../tests/print} \
          -p 'test_*.py' \
          -v

        touch "$out"
      '';

  print-render =
    pkgs.runCommand "print-render"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.python3Packages.weasyprint
          pkgs.fontconfig
          pkgs.poppler-utils
        ];
        FONTCONFIG_FILE = pkgs.paper-render.fonts;
        PRINT_PAPER_SCRIPT = ../pkgs/paper-render/scripts/print-paper.py;
        PRINT_SCRIPTS_DIR = ../pkgs/paper-render/scripts;
      }
      ''
        export HOME="$TMPDIR/home"
        mkdir -p "$HOME"
        python3 ${../tests/print/render_integration.py} -v
        touch "$out"
      '';

  printing =
    let
      nas = self.nixosConfigurations.nas.config;
      lan = import ../lib/lan.nix;
    in
    # The NAS runs the only print server. The client prints through it, and the
    # NAS admits the client and no other host.
    assert lib.all (
      name: self.nixosConfigurations.${name}.config.services.printing.enable == (name == "nas")
    ) (lib.attrNames self.nixosConfigurations);
    assert
      self.nixosConfigurations.client.config.environment.etc."cups/client.conf".text
      == "ServerName nas:631\n";
    assert lib.hasInfix "Allow ${lan.client}" nas.services.printing.allowFrom;
    assert lib.hasInfix "ip saddr ${lan.client} ip daddr ${lan.nas} tcp dport 631 accept"
      nas.networking.firewall.extraInputRules;
    assert !nas.services.printing.openFirewall;
    assert !(lib.elem 631 nas.networking.firewall.allowedTCPPorts);
    pkgs.runCommand "printing"
      {
        nativeBuildInputs = [
          pkgs.brother-print-text
          pkgs.gnugrep
        ];
      }
      ''
        brother-print-text --help \
          | grep -F 'usage: brother-print-text [--] <text...>' >/dev/null
        touch "$out"
      '';

  home-printing-wifi =
    pkgs.runCommand "home-printing-wifi" { nativeBuildInputs = [ pkgs.python3 ]; }
      ''
        HOME_PRINTING_SCRIPT=${../hosts/client/home-printing.sh} \
          python3 ${../tests/print/test_home_printing_wifi.py}
        touch "$out"
      '';

  print-plane =
    let
      nas = self.nixosConfigurations.nas.config;
      compute = self.nixosConfigurations.strix-coordinator.config;
      daemonService = nas.home-manager.users.tom.systemd.user.services.paper-daemon;
      queueUnit = nas.systemd.services.ensure-printers;
      queueGuard = queueUnit.postStart;
      queueUri = "ipp://${(import ../lib/lan.nix).printer}:631/ipp/print";
    in
    # paper-daemon restarts this unit as its one repair, so it must make the queue.
    assert lib.hasInfix "-v ${queueUri} -m everywhere" queueUnit.script;
    assert queueUnit.wantedBy == [ "multi-user.target" ];
    # A queue can exist and print nothing or blank sheets, so ensure-printers
    # checks its address, its filter and its backend (#384).
    assert lib.hasInfix queueUri queueGuard;
    assert lib.hasInfix ''cupsFilter2: "image/urf'' queueGuard;
    assert lib.hasInfix "implicitclass:" queueGuard;
    # The daemon renders on the Strix, which has the renderer.
    assert lib.elem "PAPER_RENDER_HOST=strix-coordinator" daemonService.Service.Environment;
    assert lib.any (p: lib.getName p == "paper-render") compute.environment.systemPackages;
    pkgs.runCommand "print-plane" { } ''
      ${builtins.head (lib.toList daemonService.Service.ExecStart)} --help >/dev/null 2>&1 \
        || { echo "paper-daemon --help failed" >&2; exit 1; }
      ${pkgs.paper-daemon}/bin/paper-daemon check-queue --help >/dev/null
      test -f ${pkgs.paper-daemon}/share/paper-daemon/scripts/print-auto.py
      test -f ${pkgs.paper-daemon}/share/paper-daemon/get-jobs.test
      test -f ${pkgs.paper-daemon}/share/paper-daemon/printer-state.test
      touch "$out"
    '';
}
