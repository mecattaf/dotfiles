{
  pkgs,
  self,
  lib,
}:
{
  nas-agent-host = import ../tests/nas-agent-host {
    inherit pkgs self lib;
  };

  nas-home-disk = import ../tests/nas-home-disk {
    inherit pkgs self lib;
  };

  nas-topology =
    let
      nas = self.nixosConfigurations.nas.config;
      strix = self.nixosConfigurations.strix-coordinator.config;

    in
    assert nas.services.tailscale.enable;
    assert nas.services.tailscale.useRoutingFeatures == "server";
    assert builtins.elem "--advertise-routes=10.42.0.0/24" nas.services.tailscale.extraUpFlags;
    assert builtins.elem "--advertise-routes=10.42.0.0/24" nas.services.tailscale.extraSetFlags;
    assert !builtins.any (lib.hasPrefix "--login-server=") nas.services.tailscale.extraUpFlags;
    assert !builtins.any (lib.hasInfix "tailscale.com") nas.services.tailscale.extraUpFlags;
    assert !builtins.any (lib.hasPrefix "--login-server=") nas.services.tailscale.extraSetFlags;
    assert strix.services.tailscale.enable;
    assert !builtins.any (lib.hasPrefix "--login-server=") strix.services.tailscale.extraUpFlags;
    assert !builtins.any (lib.hasPrefix "--advertise-routes") strix.services.tailscale.extraUpFlags;

    assert nas.networking.nftables.enable;
    assert !nas.programs.niri.enable;
    assert !nas.services.greetd.enable;
    assert !nas.services.pipewire.enable;
    assert !(nas.systemd.user.services ? wayvnc);
    assert !(nas.systemd.services ? wayvnc);
    assert nas.hardware.graphics.enable;
    assert builtins.hasAttr "home-manager" self.nixosConfigurations.nas.options;
    assert nas.myNas.storage.enable;
    assert nas.myNas.media.enable;
    assert nas.services.immich.enable;
    assert nas.services.navidrome.enable;
    assert nas.services.plex.enable;
    assert nas.fileSystems."/mnt/nas".fsType == "btrfs";
    assert nas.services.immich.mediaLocation == "/mnt/nas/photos";
    assert nas.services.navidrome.settings.MusicFolder == "/mnt/nas/music";
    assert !nas.services.immich.machine-learning.enable;
    assert
      nas.services.immich.environment.IMMICH_MACHINE_LEARNING_URL == "http://strix-coordinator:3003";

    assert nas.services.immich.accelerationDevices == [ "/dev/dri/renderD128" ];
    assert nas.services.immich.package.version == strix.services.immich.package.version;
    assert strix.myNasClient.useRemoteStorage;
    assert !strix.services.immich.enable;
    assert !strix.services.navidrome.enable;
    assert strix.fileSystems."/mnt/nas".fsType == "nfs4";
    assert !strix.services.caddy.enable;
    assert nas.services.caddy.enable;
    assert !(strix.systemd.sockets ? immich-relay);
    assert !(strix.systemd.sockets ? navidrome-relay);
    assert !(strix.systemd.sockets ? plex-relay);
    assert !(strix.myNasClient ? relayMedia);
    assert strix.systemd.sockets ? immich-ml-access;
    assert !(builtins.elem "wlp192s0" strix.networking.firewall.trustedInterfaces);
    assert !(builtins.elem 80 (strix.networking.firewall.interfaces.enp191s0.allowedTCPPorts or [ ]));
    assert !(builtins.elem 9292 (strix.networking.firewall.interfaces.wlp192s0.allowedTCPPorts or [ ]));
    assert !(builtins.elem 8731 (strix.networking.firewall.interfaces.wlp192s0.allowedTCPPorts or [ ]));
    assert !(builtins.elem 3003 (strix.networking.firewall.interfaces.wlp192s0.allowedTCPPorts or [ ]));
    assert nas.services.dnsmasq.enable;
    assert lib.toList nas.services.dnsmasq.settings.port == [ 0 ];
    assert builtins.elem "option:router,10.42.0.1" nas.services.dnsmasq.settings.dhcp-option;
    assert builtins.elem "option:dns-server,10.42.0.1" nas.services.dnsmasq.settings.dhcp-option;

    assert
      nas.networking.networkmanager.ensureProfiles.profiles.coordinator-fast-lane.ipv4.gateway
      == "10.42.0.3";
    assert !(nas.networking.networkmanager.ensureProfiles.profiles ? freebox-uplink);
    assert !(nas.systemd.services ? wan0-watchdog);
    assert !(nas.systemd.network.links ? "10-wan0");
    assert nas.systemd.network.links."10-lan".matchConfig.PermanentMACAddress == "ec:1a:c3:04:9d:54";
    assert nas.systemd.network.links."10-lan".linkConfig.Name == "enp1s0";
    assert !(nas.systemd.network.links ? "10-nas-lan");
    assert !(builtins.elem "usbcore.autosuspend=-1" nas.boot.kernelParams);
    assert !nas.networking.nat.enable;
    assert nas.networking.nftables.tables ? nas_upstream;
    assert nas.networking.nftables.tables ? dns_hijack;
    assert nas.boot.kernel.sysctl."net.ipv4.ip_forward" == 1;
    assert nas.boot.kernel.sysctl."net.ipv4.conf.all.send_redirects" == 0;
    assert nas.boot.kernel.sysctl."net.ipv4.conf.enp1s0.send_redirects" == 0;
    assert nas.services.adguardhome.enable;
    assert
      nas.services.adguardhome.settings.dns.bind_hosts == [
        "127.0.0.1"
        "10.42.0.1"
      ];
    assert nas.services.resolved.settings.Resolve.DNSStubListenerExtra == [ "100.65.85.114" ];
    assert nas.services.resolved.settings.Resolve.DNS == "127.0.0.1";
    assert nas.services.resolved.settings.Resolve.Domains == "~.";
    assert strix.networking.networkmanager.ensureProfiles.profiles.lan.ipv4.gateway == "10.42.0.3";
    assert strix.networking.networkmanager.ensureProfiles.profiles.lan.ipv4.dns == "10.42.0.1";
    assert strix.networking.networkmanager.ensureProfiles.profiles.lan.ipv6.method == "disabled";
    assert lib.hasInfix "mt7925e disable_aspm=1" strix.boot.extraModprobeConfig;

    assert builtins.all (
      r: r.answer == "10.42.0.1"
    ) nas.services.adguardhome.settings.filtering.rewrites;
    assert builtins.all (n: builtins.elem n nas.networking.hosts."10.42.0.1") (
      map (r: r.domain) (
        builtins.filter (
          r: !(lib.hasPrefix "*." r.domain)
        ) nas.services.adguardhome.settings.filtering.rewrites
      )
    );
    assert !strix.services.adguardhome.enable;
    assert !(nas.services.btrbk.instances ? nas);
    assert !(nas.systemd.services ? lacie-mirror);
    assert !(lib.hasInfix "lacie-mirror.service" nas.services.udev.extraRules);
    assert nas.myNas.models.enable;
    assert !nas.services.atticd.enable;
    assert !(lib.elem "http://nas:8080/fleet" nas.nix.settings.extra-substituters);
    assert !nas.services.paperless.enable;
    assert nas.services.caddy.virtualHosts ? "http://photos.internal";
    assert nas.services.caddy.virtualHosts ? "http://music.internal";
    assert nas.services.caddy.virtualHosts ? "http://videos.internal";
    assert !(nas.services.caddy.virtualHosts ? "http://drain.internal");
    assert !(nas.services.caddy.virtualHosts ? "http://paperless.internal");
    assert lib.hasInfix "default_bind 10.42.0.1 127.0.0.1" nas.services.caddy.globalConfig;
    assert
      let
        pre = nas.systemd.services.caddy.serviceConfig.ExecStartPre;
        guard = builtins.head (builtins.filter (x: lib.hasInfix "wait-caddy-lan" "${x}") pre);
        text = guard.text;
      in
      lib.hasInfix "seq 30" text
      && lib.hasInfix "addr show dev enp1s0" text
      && lib.hasInfix "10\\.42\\.0\\.1/" text
      && lib.hasInfix "exit 1" text;
    assert builtins.elem "NetworkManager-ensure-profiles.service" nas.systemd.services.caddy.after;
    assert !(builtins.elem "tailscale0" nas.networking.firewall.trustedInterfaces);
    assert !nas.services.jellyfin.enable;
    pkgs.runCommand "nas-topology" { } ''
      touch "$out"
    '';

  update-center =
    let
      nas = self.nixosConfigurations.nas.config;
    in
    assert !(nas.myNas ? updateCenter);
    assert !(nas.systemd.services ? update-center);
    assert !(nas.services.nginx.virtualHosts ? fleet-candidates);
    assert !(lib.hasInfix "8734" nas.networking.firewall.extraInputRules);
    assert !(builtins.any (p: lib.getName p == "update-center-publish") nas.environment.systemPackages);
    pkgs.runCommand "update-center" { } ''
      touch "$out"
    '';
}
