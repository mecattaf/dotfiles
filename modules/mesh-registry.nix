let
  lan = import ../lib/lan.nix;
in
builtins.mapAttrs
  (
    name: host:
    let
      names = [ name ] ++ (host.extraNames or [ ]);
      address = lan.${name} or null;
    in
    host
    // {
      inherit names address;
      aliases = names ++ (if address == null then [ ] else [ address ]);
    }
  )
  {
    strix-coordinator = {
      extraNames = [ "strix" ];
      hostKey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHW/ewZ8oVtSfS9OGVd9rBs3E/ROgUEebxkRH3rYfGG2 strix-coordinator-cutover-20261023";
      userKey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINwxGJ4IgTFfdMI+A2SDJO/E3jsZ7M/5McAioO87VX8Z tom@mesh-20260729";
    };

    # Reserve this address even while dormant. The replacement needs its own keys.
    strix-worker = {
      dormant = true;
      hostKey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIIJBGzAq5wvS0olgNKONXK22r/+c+xo2xanMXZVIxqXH strix-worker-cutover-20261023";
      userKey = "";
    };

    ps4-dummy = {
      dormant = true;
      hostKey = "";
      userKey = "";
    };

    client = {
      hostKey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAoNjOhvz1H+SO5AhDdb4Z1FZlzUC+/KlMR1Oa7V0+YM root@zenbook-duo";
      userKey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINwxGJ4IgTFfdMI+A2SDJO/E3jsZ7M/5McAioO87VX8Z tom@mesh-20260729";
    };

    nas = {
      hostKey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJ0sfr0Sr5HaHKEAn/aO4qPbixN7PDYwIpuQvLlue4dU root@nas";
      userKey = "";
      # The unencrypted ESP must never carry the normal SSH host key.
      initrd = {
        port = 2222;
        hostKey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMV7savPhR8V+ap9amSXIp8BlS4fgRvh/8sqTqzQQXwI root@nas-initrd-20261027";
      };
    };
  }
