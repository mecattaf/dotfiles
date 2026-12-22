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
      nasCfg = self.nixosConfigurations.nas.config;
      clientCfg = self.nixosConfigurations.client.config;
      computeHosts = [
        self.nixosConfigurations.strix-coordinator.config
        self.nixosConfigurations.strix-worker.config
      ];
      activeHosts = [
        nasCfg
      ];
      expectedPrinter = {
        name = "Brother_HL_L2445DW";
        description = "Brother HL-L2445DW";
        location = "Home";
        deviceUri = "ipp://10.42.0.4:631/ipp/print";
        model = "everywhere";
        ppdOptions = {
          PageSize = "A4";
          "printer-is-shared" = "true";
        };
      };
    in
    assert lib.all (host: host.services.printing.enable) activeHosts;
    assert lib.all (host: !host.services.printing.enable && !host.services.avahi.enable) computeHosts;
    assert nasCfg.services.avahi.enable;
    assert nasCfg.services.avahi.settings.server.allow-interfaces == [ "enp1s0" ];
    assert !nasCfg.services.avahi.openFirewall;
    assert !nasCfg.services.printing.openFirewall;
    assert
      nasCfg.services.printing.listenAddresses == [
        "localhost:631"
        "10.42.0.1:631"
      ];
    assert nasCfg.services.printing.allowFrom == "Allow localhost\nAllow 10.42.0.16";
    assert lib.hasInfix ''iifname "enp1s0" ip saddr 10.42.0.16 ip daddr 10.42.0.1 tcp dport 631 accept''
      nasCfg.networking.firewall.extraInputRules;
    assert !(builtins.elem 631 nasCfg.networking.firewall.allowedTCPPorts);
    assert nasCfg.systemd.sockets.cups.socketConfig.FreeBind;
    assert !clientCfg.services.printing.enable;
    assert !clientCfg.systemd.services.ensure-printers.enable;
    assert clientCfg.hardware.printers.ensurePrinters == [ ];
    assert clientCfg.environment.etc."cups/client.conf".text == "ServerName nas:631\n";
    assert builtins.elem clientCfg.services.printing.package clientCfg.environment.systemPackages;
    assert lib.all (host: host.services.resolved.settings.Resolve.MulticastDNS == false) activeHosts;
    assert lib.all (
      host: host.hardware.printers.ensureDefaultPrinter == expectedPrinter.name
    ) activeHosts;
    assert lib.all (host: host.hardware.printers.ensurePrinters == [ expectedPrinter ]) activeHosts;
    assert lib.all (
      host:
      builtins.any (p: (p.name or "") == pkgs.brother-print-text.name) host.environment.systemPackages
    ) activeHosts;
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
      hosts = lib.attrValues (lib.mapAttrs (_: host: host.config) self.nixosConfigurations);
      printingHosts = builtins.filter (host: host.services.printing.enable) hosts;
      nas = self.nixosConfigurations.nas.config;
      brainHome = nas.home-manager.users.tom;
      compute = self.nixosConfigurations.strix-coordinator.config;
      daemonService = brainHome.systemd.user.services.paper-daemon;
      postStart = self.nixosConfigurations.nas.config.systemd.services.ensure-printers.postStart;
    in
    assert printingHosts != [ ];
    assert lib.all (host: !host.services.printing.browsed.enable) printingHosts;
    assert lib.all (
      host:
      let
        guard = host.systemd.services.ensure-printers.postStart;
      in
      lib.hasInfix "ipp://10.42.0.4:631/ipp/print" guard
      && lib.hasInfix ''cupsFilter2: "image/urf'' guard
      && lib.hasInfix "implicitclass:" guard
    ) printingHosts;
    assert lib.hasInfix "ipp://10.42.0.4:631/ipp/print" postStart;
    assert lib.hasInfix ''cupsFilter2: "image/urf'' postStart;
    assert lib.hasInfix "implicitclass:" postStart;
    assert nas.services.printing.enable;
    assert brainHome.systemd.user.paths ? paper-daemon;
    assert
      brainHome.systemd.user.paths.paper-daemon.Path.PathChanged
      == "%h/.local/share/utility-data/paper/intake";
    assert !(brainHome.systemd.user.timers ? paper-daemon-sweep);
    assert brainHome.systemd.user.timers ? paper-daemon-flush;
    assert brainHome.systemd.user.timers.paper-daemon-flush.Timer.Persistent;
    assert daemonService.Unit.X-RestartIfChanged == false;
    assert daemonService.Unit.StartLimitIntervalSec == 0;
    assert lib.elem "PAPER_RENDER_HOST=strix-coordinator" daemonService.Service.Environment;
    assert !(brainHome.systemd.user.services ? paper-print-flush);
    assert !(compute.home-manager.users.tom.systemd.user.paths ? paper-daemon);
    assert builtins.any (
      package: lib.getName package == "paper-render"
    ) compute.environment.systemPackages;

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
