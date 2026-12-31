{ lan, ... }:
let
  # A reservation fixes the address whatever the lease length, so these use the
  # pool's 12h. An infinite lease kept a retired MAC's claim on .2 (#920).
  lease = name: mac: "${mac},${name},${lan.${name}}";
in
{
  # Clients use .1 for gateway + DNS. The NAS filters and returns internet
  # traffic through the same Ethernet port to BE550 .3, whose WAN is Freebox.
  boot.kernel.sysctl = {
    "net.ipv4.ip_forward" = 1;
    "net.ipv4.conf.all.send_redirects" = 0;
    "net.ipv4.conf.default.send_redirects" = 0;
    "net.ipv4.conf.enp1s0.send_redirects" = 0;
    "net.ipv4.conf.all.accept_redirects" = 0;
    "net.ipv4.conf.default.accept_redirects" = 0;
    "net.ipv4.conf.enp1s0.accept_redirects" = 0;
  };

  services.dnsmasq = {
    enable = true;
    settings = {
      port = 0; # DHCP only; AdGuard owns DNS.
      interface = "enp1s0";
      bind-dynamic = true;
      dhcp-range = "10.42.0.10,10.42.0.200,255.255.255.0,12h";
      dhcp-option = [
        "option:router,${lan.nas}"
        "option:dns-server,${lan.nas}"
      ];
      dhcp-authoritative = true;
      dhcp-host = [
        (lease "strix-coordinator" "9c:bf:0d:00:f6:73")
        (lease "strix-worker" "9c:bf:0d:01:cc:65") # Verify the replacement MAC before enrollment.
        (lease "be550" "98:03:8e:6b:61:e2")
        (lease "printer" "08:f9:7e:55:f3:96")
        (lease "client" "a0:b3:39:06:75:a7")
      ];
    };
  };

  networking.firewall.extraInputRules = ''
    iifname "enp1s0" udp dport 67 accept comment "LAN DHCP"
    iifname "enp1s0" udp dport 53 accept comment "LAN AdGuard"
    iifname "enp1s0" tcp dport 53 accept comment "LAN AdGuard TCP"
  '';

  # Source NAT makes BE550 send replies back through the NAS. LAN traffic and
  # Tailscale forwarding retain their original paths and identities.
  networking.nftables.tables.nas_upstream = {
    family = "ip";
    content = ''
      chain postrouting {
        type nat hook postrouting priority srcnat; policy accept;
        iifname "enp1s0" oifname "enp1s0" ip saddr ${lan.subnet} ip daddr != ${lan.subnet} counter snat to ${lan.nas}
      }
    '';
  };

  # These rules apply to clients routed through the NAS. Selecting BE550 .3
  # directly is an accepted bypass. NAS-originated upstream DNS is unaffected.
  networking.nftables.tables.dns_hijack = {
    family = "inet";
    content = ''
      chain prerouting {
        type nat hook prerouting priority dstnat; policy accept;
        iifname != "enp1s0" return
        ip daddr ${lan.nas} return
        ip saddr ${lan.subnet} udp dport 53 dnat ip to ${lan.nas}
        ip saddr ${lan.subnet} tcp dport 53 dnat ip to ${lan.nas}
      }
      chain forward {
        type filter hook forward priority filter; policy accept;
        iifname "enp1s0" ip saddr ${lan.subnet} tcp dport 853 drop
        iifname "enp1s0" ip saddr ${lan.subnet} ip daddr {
          8.8.8.8, 8.8.4.4,
          1.1.1.1, 1.0.0.1,
          9.9.9.9, 149.112.112.112,
          208.67.222.222, 208.67.220.220
        } tcp dport 443 drop
      }
    '';
  };
}
