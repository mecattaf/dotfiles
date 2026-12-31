{
  config,
  lib,
  pkgs,
  lan,
  ...
}:
# NAS DNS policy. AdGuard owns loopback + LAN; resolved owns its own loopback
# stub and the tailnet listener. A missing tailnet address cannot prevent
# AdGuard from starting. Filter history and the retired workaround live in Git.
let
  isLanResolver = config.networking.hostName == "nas";
  frontDoorAddr = if isLanResolver then lan.nas else "127.0.0.1";
  internalNames = [
    "photos.internal"
    "music.internal"
    "videos.internal"
    "handwriting.internal"
  ];

in
{
  services.adguardhome = {
    enable = true;
    mutableSettings = false;
    openFirewall = false;
    settings = {
      http.address = "127.0.0.1:3000";
      dns = {
        bind_hosts = [
          "127.0.0.1"
        ]
        ++ lib.optionals isLanResolver [ lan.nas ];
        port = 53;
        upstream_dns = [
          "https://1.1.1.1/dns-query"
          "https://1.0.0.1/dns-query"
          "https://9.9.9.9/dns-query"
        ];
        bootstrap_dns = [
          "1.1.1.1"
          "9.9.9.9"
        ];
        upstream_mode = "load_balance";

        fallback_dns = [
          "9.9.9.9"
          "149.112.112.112"
        ];

        cache_enabled = true;
        cache_size = 4194304; # bytes; AdGuard's default, pinned
        cache_optimistic = true;

        enable_dnssec = true;

        edns_client_subnet.enabled = false;

        # No LAN server answers reverse lookups (dnsmasq runs with DNS off).
        # Left on, AdGuard sends them to resolved, which sends them back here,
        # until both time out after 15 to 30 s (#915). Off, an unknown private
        # address gets NXDOMAIN at once; fleet hosts still answer from /etc/hosts.
        use_private_ptr_resolvers = false;

        ratelimit = 100;
        ratelimit_subnet_len_ipv4 = 32;
        ratelimit_subnet_len_ipv6 = 64;
        ratelimit_whitelist = [
          "127.0.0.1"
        ]
        ++ lib.optionals isLanResolver [
          lan.nas
          lan.strix-coordinator
          lan.strix-worker
        ];
      };

      filtering = {
        protection_enabled = true;
        filtering_enabled = true;

        # Private artifact hosting is retired. Public artifact names use their
        # actual public DNS instead of being shadowed by the NAS.
        rewrites = map (domain: {
          enabled = true;
          inherit domain;
          answer = frontDoorAddr;
        }) internalNames;
      };

      filters = [
        {
          enabled = true;
          id = 1;
          name = "AdGuard DNS filter";
          url = "https://adguardteam.github.io/HostlistsRegistry/assets/filter_1.txt";
        }
        {
          enabled = true;
          id = 2;
          name = "Steven Black hosts";
          url = "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts";
        }
        {
          enabled = true;
          id = 3;
          name = "Hagezi Pro";
          url = "https://raw.githubusercontent.com/hagezi/dns-blocklists/main/adblock/pro.txt";
        }
        {
          enabled = true;
          id = 4;
          name = "Hagezi Threat Intelligence Feeds (medium)";
          url = "https://raw.githubusercontent.com/hagezi/dns-blocklists/main/adblock/tif.medium.txt";
        }
      ];

      querylog = {
        enabled = true;
        file_enabled = true;
        interval = "720h"; # 30 days
      };
      statistics = {
        enabled = true;
        interval = "2160h"; # 90 days, up from AdGuard's 24h default
      };
    };
  };

  services.resolved.settings.Resolve = {
    DNS = "127.0.0.1";
    Domains = "~.";
    # resolved uses freebind: tailnet enrollment is not a LAN DNS dependency.
    DNSStubListenerExtra = lib.optionals isLanResolver [ "100.65.85.114" ];
  };

  networking.hosts = lib.optionalAttrs isLanResolver {
    ${frontDoorAddr} = internalNames;
  };

  systemd.services.adguardhome = lib.mkIf isLanResolver {
    after = [
      "NetworkManager-ensure-profiles.service"
      "systemd-resolved.service"
    ];
    wants = [ "NetworkManager-ensure-profiles.service" ];
    serviceConfig.ExecStartPre = pkgs.writeShellScript "wait-adguard-lan" ''
      for _ in $(${pkgs.coreutils}/bin/seq 30); do
        if ${pkgs.iproute2}/bin/ip -4 addr show dev enp1s0 | ${pkgs.gnugrep}/bin/grep -q '${lib.escapeRegex lan.nas}/'; then
          exit 0
        fi
        ${pkgs.coreutils}/bin/sleep 1
      done
      echo "NAS LAN address unavailable" >&2
      exit 1
    '';
  };

  networking.firewall.interfaces.tailscale0 = lib.mkIf isLanResolver {
    allowedUDPPorts = [ 53 ];
    allowedTCPPorts = [ 53 ];
  };
}
