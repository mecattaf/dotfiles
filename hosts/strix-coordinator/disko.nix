{
  # Install target: the internal WD_BLACK SN7100 1TB NVMe, serial 25140U804698.
  # NVMe enumeration changes across boots; only this serial is an install
  # target. The other SN7100 of the fleet (26051Y809195) is the NAS's live 1 TB
  # SSD (lsblk on nas, 2026-12-31), not a disk of any Strix.
  #
  # The explicit partition `uuid`s are the ones the disk has carried since
  # August. disko then formats and mounts by-partuuid instead of by-partlabel:
  # a label is writable and can be duplicated on a second disk.
  #
  # DESTRUCTIVE: an explicit disko or nixos-anywhere run wipes this disk.
  # `nixos-rebuild switch` never partitions.
  #
  # One btrfs (Tom, 2026-12-31). What each subvolume keeps: ./impermanence.nix.
  disko.devices.disk.main = {
    type = "disk";
    device = "/dev/disk/by-id/nvme-WD_BLACK_SN7100_1TB_25140U804698";
    content = {
      type = "gpt";
      partitions = {
        ESP = {
          size = "1G";
          type = "EF00";
          uuid = "bbfd7cf3-0014-4ed4-b26c-d841dc6e36a0";
          content = {
            type = "filesystem";
            format = "vfat";
            mountpoint = "/boot";
            mountOptions = [ "umask=0077" ];
          };
        };
        root = {
          size = "100%";
          uuid = "155d5ec6-48fd-477c-a80d-005e732810af";
          content =
            let
              mountOptions = [
                "compress=zstd:1"
                "noatime"
              ];
            in
            {
              type = "btrfs";
              extraArgs = [
                "-f"
                "-L"
                "strix"
              ];
              subvolumes = {
                "/nix" = {
                  mountpoint = "/nix";
                  inherit mountOptions;
                };
                "/persist" = {
                  mountpoint = "/persist";
                  inherit mountOptions;
                };
                # Deleted and recreated at every boot by scratch-reset.service.
                "/persist/scratch" = { };
                "/models" = {
                  mountpoint = "/var/lib/local-models";
                  inherit mountOptions;
                };
              };
            };
        };
      };
    };
  };
  disko.devices.nodev."/" = {
    fsType = "tmpfs";
    mountOptions = [
      "size=4G"
      "mode=755"
    ];
  };
}
