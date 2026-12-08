{ pkgs }:
let
  networkRoot = {
    enable = true;
    server = "192.168.1.1";
    exportPath = "/srv/ps4-test-root";
    address = "192.168.1.2/24";
    gateway = "192.168.1.1";
    interface = "eth1";
  };
  platform = pkgs.callPackage ../../pkgs/ps4-platform {
    kernelVariant = "universal";
    inherit networkRoot;
  };
  staticBox = pkgs.busybox.override { enableStatic = true; };
  staticBin = pkgs.runCommand "ps4-netroot-vm-busybox-bin" { } ''
    ln -s ${staticBox}/bin "$out"
  '';
in
pkgs.testers.runNixOSTest {
  name = "ps4-network-root-handoff";
  globalTimeout = 240;

  nodes = {
    server =
      { lib, nodes, ... }:
      let
        clientSystem = nodes.client.system.build.toplevel;
        registration = pkgs.closureInfo { rootPaths = [ clientSystem ]; };
      in
      {
        virtualisation.memorySize = 1024;
        virtualisation.diskSize = 4096;
        networking.interfaces.eth1.ipv4.addresses = lib.mkForce [
          {
            address = "192.168.1.1";
            prefixLength = 24;
          }
        ];
        networking.firewall.allowedTCPPorts = [
          2049
          20048
        ];
        networking.firewall.allowedUDPPorts = [ 20048 ];
        services.nfs.server = {
          enable = true;
          mountdPort = 20048;
          exports = "/srv/ps4-test-root 192.168.1.2(rw,sync,no_subtree_check,no_root_squash,fsid=74)";
        };
        systemd.services.prepare-client-root = {
          before = [
            "nfs-server.service"
            "nfs-mountd.service"
          ];
          requiredBy = [ "nfs-server.service" ];
          path = [ pkgs.util-linux ];
          serviceConfig = {
            Type = "oneshot";
            RemainAfterExit = true;
          };
          script = ''
            mkdir -p /srv/ps4-test-root/{etc,sbin,nix/store,nix/var/nix/profiles,var,tmp,root}
            touch /srv/ps4-test-root/etc/NIXOS
            ln -s ${clientSystem} /srv/ps4-test-root/nix/var/nix/profiles/system
            printf '#!%s\nexec %s/init\n' ${pkgs.runtimeShell} ${clientSystem} > /srv/ps4-test-root/sbin/init
            chmod 755 /srv/ps4-test-root/sbin/init
            cp ${registration}/registration /srv/ps4-test-root/nix-path-registration
            while IFS= read -r storePath; do
              cp -a --reflink=auto "$storePath" /srv/ps4-test-root/nix/store/
            done < ${registration}/store-paths
          '';
        };
      };

    client = { lib, ... }: {
      imports = [ ../../hosts/ps4-dummy/netroot.nix ];
      myPs4.networkRoot = networkRoot;
      virtualisation.memorySize = 1536;
      virtualisation.qemu.consoles = [ "ttyS0,115200n8" ];
      virtualisation.useDefaultFilesystems = false;
      virtualisation.diskImage = null;
      virtualisation.fileSystems = lib.mkForce { };
      virtualisation.sharedDirectories = lib.mkForce { };
      networking.interfaces = lib.mkForce { };
      networking.useDHCP = false;
      services.resolved.enable = true;
      boot.kernelParams = [
        "root=/dev/nfs"
        "net.ifnames=0"
      ];
      boot.initrd.systemd.enable = false;
      boot.initrd.network.enable = lib.mkForce false;
      boot.initrd.kernelModules = [
        "virtio_net"
        "nfs"
        "nfsv3"
      ];
      boot.initrd.extraFiles = {
        "/bin".source = staticBin;
        "/ps4-init-nfs".source = platform.initramfs.initScript;
      };
      boot.initrd.postDeviceCommands = lib.mkAfter ''
        # Native stage 1 loads the generic VM's modules. Then the exact PS4
        # NFS script owns root mounting and switch_root. No PS4 hardware is
        # emulated, and the graphics/key bytes below are explicit fixtures.
        udevadm control --exit
        mkdir -p /lib/firmware/amdgpu /key
        echo VM-FIXTURE-NOT-CONSOLE-FIRMWARE > /lib/firmware/amdgpu/fixture.bin
        echo VM-FIXTURE-NOT-A-REAL-KEY > /key/eap_hdd_key.bin
        exec /bin/sh /ps4-init-nfs
      '';
    };
  };

  testScript = ''
    server.start()
    server.wait_for_unit("prepare-client-root.service")
    server.wait_for_unit("nfs-server.service")
    client.start()
    client.wait_for_unit("multi-user.target")
    client.succeed("findmnt -no FSTYPE / | grep '^nfs$'")
    client.succeed("ip -4 address show eth1 | grep '192.168.1.2/24'")
    client.succeed("systemctl is-active NetworkManager")
    client.succeed("test -f /run/ps4-firmware/amdgpu/fixture.bin")
    client.succeed("test ! -e /key/eap_hdd_key.bin")
    client.succeed("findmnt -no FSTYPE /run | grep '^tmpfs$'")
    client.succeed("echo nfs-handoff-persisted > /var/lib/ps4-netroot-proof; sync")
    server.succeed("grep nfs-handoff-persisted /srv/ps4-test-root/var/lib/ps4-netroot-proof")
  '';
}
