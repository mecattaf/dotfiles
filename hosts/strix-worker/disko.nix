{
  # Placeholder: no worker machine exists yet. When the replacement arrives,
  # copy the layout of ../strix-coordinator/disko.nix (one btrfs) and set the
  # new disk's own by-id path. The path below exists on no host, so disko can
  # wipe nothing with it.
  disko.devices.disk.w1t = {
    type = "disk";
    device = "/dev/disk/by-id/SET-AT-INSTALL-strix-worker";
    content = {
      type = "gpt";
      partitions = {
        ESP = {
          size = "1G";
          type = "EF00";
          content = {
            type = "filesystem";
            format = "vfat";
            mountpoint = "/boot";
            mountOptions = [ "umask=0077" ];
          };
        };
        root = {
          size = "100%";
          content = {
            type = "filesystem";
            format = "ext4";
            mountpoint = "/";
          };
        };
      };
    };
  };
}
