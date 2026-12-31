# The ephemeral VM behind `vm` (docs/microvm.md). Its runner starts in a
# directory that holds work/, and leaves nothing outside it.
{ inputs, pkgs, ... }:
let
  browser = "${pkgs.chromium}/bin/chromium";
in
{
  imports = [ inputs.microvm.nixosModules.microvm ];

  networking.hostName = "vm";
  networking.firewall.enable = false;
  system.stateVersion = "26.11";

  microvm = {
    hypervisor = "qemu";
    vcpu = 8;
    mem = 16384;
    registerClosure = false;
    shares = [
      {
        proto = "9p";
        tag = "store";
        source = "/nix/store";
        mountPoint = "/nix/store";
        readOnly = true;
      }
      {
        # Relative on purpose: qemu resolves it against its working directory.
        proto = "9p";
        tag = "work";
        source = "work";
        mountPoint = "/work";
      }
    ];
    # microvm.forwardPorts only takes TCP ports, which two VMs would fight over.
    # A socket in the working directory belongs to one VM. qemu wants its
    # absolute path, which only the running script knows.
    extraArgsScript = "${pkgs.writeShellScript "vm-net" ''
      echo "-netdev user,id=net0,ipv6=off,hostfwd=unix:$PWD/devtools.sock-:9223" \
        "-device virtio-net-pci,netdev=net0,romfile="
    ''}";
  };

  systemd.network = {
    networks."10-user" = {
      matchConfig.Type = "ether";
      networkConfig.DHCP = "ipv4";
    };
    wait-online.enable = true;
  };

  users.users.vm = {
    isNormalUser = true;
    uid = 1000;
  };

  environment.systemPackages = with pkgs; [
    bun
    cargo
    chromium
    gcc
    git
    nodejs
    pnpm
    python3
    rustc
    uv
  ];
  environment.variables = {
    CHROME_PATH = browser;
    PUPPETEER_EXECUTABLE_PATH = browser;
    PUPPETEER_SKIP_DOWNLOAD = "1";
    PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH = browser;
    PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = "1";
  };
  programs.nix-ld.enable = true; # npm and uv fetch prebuilt binaries
  fonts.enableDefaultPackages = true;

  systemd.services.vm-job = {
    wantedBy = [ "multi-user.target" ];
    wants = [ "network-online.target" ];
    after = [ "network-online.target" ];
    unitConfig = {
      RequiresMountsFor = "/work";
      SuccessAction = "poweroff";
      FailureAction = "poweroff";
    };
    serviceConfig = {
      User = "vm";
      WorkingDirectory = "/work";
      ExecStart = pkgs.writeScript "vm-job" ''
        #!${pkgs.bash}/bin/bash -l
        bash .vm/cmd >.vm/log 2>&1 </dev/null
        echo $? >.vm/exit
      '';
    };
  };

  # Chromium only listens on the guest's loopback, which the user network
  # cannot reach.
  systemd.sockets.devtools = {
    wantedBy = [ "sockets.target" ];
    listenStreams = [ "0.0.0.0:9223" ];
  };
  systemd.services.devtools.serviceConfig.ExecStart =
    "${pkgs.systemd}/lib/systemd/systemd-socket-proxyd 127.0.0.1:9222";
}
