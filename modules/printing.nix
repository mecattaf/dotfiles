{
  config,
  lib,
  pkgs,
  lan,
  ...
}:

let
  queue = "Brother_HL_L2445DW";
  deviceUri = "ipp://${lan.printer}:631/ipp/print";
in
# Home-printer plane. common.nix imports it fleet-wide, but the CUPS queue
# lives only on the brain (the NAS), next to paper-daemon. The Zenbook uses
# that queue as a CUPS client; neither it nor the Strix hosts run a scheduler.
# Avahi on the NAS is
# declared by hosts/nas/discovery.nix (enp1s0 only, firewall closed).
lib.mkIf (config.myFleet.has "brain") {
  # CUPS supplies Chrome's system print dialog and the lp/lpr CLI. The Brother
  # HL-L2445DW speaks IPP Everywhere, so the permanent queue is driverless;
  # brlaser remains installed only as the already-proven fallback.
  services.printing = {
    enable = true;
    drivers = [ pkgs.brlaser ];
    # cups-browsed rewrites the fixed IPP queue to an unreliable implicitclass backend.
    browsed.enable = false;
    # Chrome runs on the Zenbook. Share the persistent queue with its
    # DHCP-reserved LAN address, while paper-daemon keeps using loopback.
    # No discovery or public/tailnet listener is needed.
    listenAddresses = [
      "localhost:631"
      "${lan.nas}:631"
    ];
    allowFrom = [
      "localhost"
      lan.client
    ];
    openFirewall = false;
  };

  networking.firewall.extraInputRules = ''
    iifname "enp1s0" ip saddr ${lan.client} ip daddr ${lan.nas} tcp dport 631 accept comment "Zenbook printing"
  '';

  # sockets.target can precede the static LAN address at boot.
  systemd.sockets.cups.socketConfig.FreeBind = true;

  # Discovery alone creates an on-demand temporary queue, which Chrome does
  # not reliably enumerate. Keep one persistent A4 queue with the name already
  # used on strix.
  #
  # The queue dials the printer's PINNED LAN ADDRESS, not its mDNS name
  # (2026-08-21): in Deep Sleep the Brother's mDNS responder goes fully mute
  # (avahi-resolve times out even while the IP answers pings), so a .local
  # deviceUri strands jobs exactly when the printer has been idle a while —
  # which is always, for a home printer. The address is safe to hardcode
  # because the NAS pins it by MAC (hosts/nas/router.nix dhcp-host:
  # 10.42.0.4); an IPP connect to the IP wakes the printer from
  # Deep Sleep reliably. On any network where 10.42.0.4 isn't this printer
  # (laptops roaming), the queue simply errors instead of printing somewhere
  # unexpected — acceptable.
  #
  # This unit is ours, not hardware.printers: since 26.11 NixOS runs lpadmin in
  # cups.service's own ExecStartPost, where a sleeping printer would fail the
  # whole scheduler, and it no longer has an ensure-printers.service.
  #
  # `lpadmin -m everywhere` fetches capabilities from the live printer. A
  # sleeping/offline household printer must not permanently poison a fleet
  # update, so retry slowly. The old NixOS unit was also observed to
  # exit successfully without creating its queue; strix's live queue
  # had to be created by hand after that exact silent no-op. The explicit
  # lpstat postcondition turns it into a visible failure and retry.
  #
  # 2026-09-13 (#384): "the queue exists" is not "the queue prints". Both
  # 2026-09-11/12 failures passed `lpstat -p`: job 303 went to a queue whose
  # DeviceURI cups-browsed had rewritten to implicitclass:// (nothing came
  # out, cupsd said completed), and job 304 went to a raw queue with no PPD
  # (ten blank sheets — the Brother takes only urf/pwg, never PDF). So the
  # postcondition is the pinned DeviceURI, the PPD carrying the urf filter
  # (root can read the 0640 file here), and no leftover cups-browsed
  # temporary queue: MEASURED 2026-09-13 the worker still carried
  # `Brother_HL_L2445DW@BRW08F97E55F396.local` on implicitclass:// with a
  # urf-less PPD from before browsed was disabled. Those are deleted, not
  # merely reported — nothing recreates them now — and then asserted gone.
  # paper-daemon runs this same unit as its one repair.
  systemd.services.ensure-printers = {
    description = "Ensure the declared CUPS printer";
    wantedBy = [ "multi-user.target" ];
    wants = [ "cups.service" ];
    after = [ "cups.service" ];
    startLimitIntervalSec = 0;
    # cups.socket starts cupsd again for the checks below.
    script = ''
      ${pkgs.cups}/bin/lpadmin -p ${queue} -v ${deviceUri} -m everywhere \
        -D 'Brother HL-L2445DW' -L Home -o PageSize=A4 -o printer-is-shared=true -E
      ${pkgs.cups}/bin/lpadmin -d ${queue}
      systemctl stop cups.service
    '';
    postStart =
      let
        lpstat = "${pkgs.cups}/bin/lpstat";
        grep = "${pkgs.gnugrep}/bin/grep";
        sed = "${pkgs.gnused}/bin/sed";
      in
      ''
        ${lpstat} -p ${queue} >/dev/null

        ${lpstat} -v | ${sed} -n 's/^device for \(.*\): implicitclass:.*/\1/p' \
          | while IFS= read -r stale; do
              echo "removing stale cups-browsed queue $stale" >&2
              ${pkgs.cups}/bin/lpadmin -x "$stale"
            done
        if ${lpstat} -v | ${grep} -q 'implicitclass:'; then
          echo "an implicitclass:// queue survived removal: $(${lpstat} -v)" >&2
          exit 1
        fi

        device="$(${lpstat} -v ${queue})"
        if [ "$device" != "device for ${queue}: ${deviceUri}" ]; then
          echo "${queue} DeviceURI is not pinned: $device" >&2
          exit 1
        fi
        if ! ${grep} -q 'cupsFilter2: "image/urf' /etc/cups/ppd/${queue}.ppd; then
          echo "/etc/cups/ppd/${queue}.ppd is missing or has no image/urf filter (raw queue)" >&2
          exit 1
        fi
      '';
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      Restart = "on-failure";
      RestartSec = "5min";
      # Boot race, observed 2026-08-21 21:26:06 (seven seconds into the
      # boot): network-online.target says yes before the wifi has even
      # associated, lpadmin gets "Host is down", and the failure tripwire
      # screams on every reboot — even though the 5-min retry above then
      # quietly heals it. House doctrine: wait for the printer's reality,
      # not a target's word (the adguardhome wait-bind-addrs pattern). Up
      # to 90s for the IPP port, then proceed regardless — the `-` prefix
      # means a genuinely offline printer degrades to the retry loop, not
      # a louder failure.
      ExecStartPre = "-${pkgs.writeShellScript "wait-printer-reachable" ''
        for _ in $(${pkgs.coreutils}/bin/seq 90); do
          if ${pkgs.bash}/bin/bash -c 'exec 3<>/dev/tcp/${lan.printer}/631' 2>/dev/null; then
            exit 0
          fi
          ${pkgs.coreutils}/bin/sleep 1
        done
        echo "printer ${lan.printer}:631 unreachable after 90s; letting lpadmin try anyway" >&2
      ''}";
    };
  };

  # Print-document faces are explicit even though google-fonts already covers
  # part of this set in common.nix. These names are the stable profiles used by
  # the print skill: book (Garamond/Baskerville), editorial (Source Serif),
  # Times-compatible academic, LaTeX/Computer Modern, and Apple-like sans.
  fonts.packages = with pkgs; [
    eb-garamond
    libre-baskerville
    source-serif
    liberation_ttf
    lmodern
    inter
  ];

  # Claude Code's bounded raw-9100 path for trivial text. It defaults to the
  # printer's DHCP-reserved address and appends CRLF + form feed; rendered
  # documents continue through CUPS (`lp`) instead.
  environment.systemPackages = [
    pkgs.brother-print-text
    pkgs.poppler-utils # pdfinfo/pdftoppm: enforce page count and inspect before lp
  ];
}
