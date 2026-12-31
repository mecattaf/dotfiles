{ config, lib, ... }:
# Front panel LEDs of the DXP2800 GT. They sit behind a Chipsea CS201x EC on
# the Super I/O ports, not on I2C, so miskcoo's led-ugreen module cannot reach
# them (miskcoo/ugreen_leds_controller#123). Until a driver takes over, the EC
# keeps cycling its boot animation.
#
# The module registers the four LEDs as multicolor LED class devices
# (ugreen:rgb:{power,lan,disk-1,disk-2}), so the kernel's own netdev trigger
# drives LAN. The kernel has no per-disk trigger: mainline has none, and
# libata's is compiled out. Disk LEDs therefore show presence per bay; they
# do not blink on activity.
let
  # Bay order is assumed from the AHCI port numbers. Only bay 1 is populated.
  bays = {
    "disk-1" = "pci-0000:05:00.0-ata-1.0";
    "disk-2" = "pci-0000:05:00.0-ata-2.0";
  };
  white = "255 255 255";
  green = "0 255 0";

  # Both orders are covered: at boot the disks usually exist before the LED
  # is registered, and when a disk is hot-plugged the LED already exists.
  bayRules = led: idPath: ''
    ACTION=="add", SUBSYSTEM=="leds", KERNEL=="ugreen:rgb:${led}", ATTR{multi_intensity}="${green}"
    ACTION=="add", SUBSYSTEM=="leds", KERNEL=="ugreen:rgb:${led}", TEST=="/dev/disk/by-path/${idPath}", ATTR{brightness}="255"
    ACTION=="add", SUBSYSTEM=="block", ENV{DEVTYPE}=="disk", ENV{ID_PATH}=="${idPath}", ATTR{[leds/ugreen:rgb:${led}]brightness}="255"
    ACTION=="remove", SUBSYSTEM=="block", ENV{DEVTYPE}=="disk", ENV{ID_PATH}=="${idPath}", ATTR{[leds/ugreen:rgb:${led}]brightness}="0"
  '';
in
{
  boot.extraModulePackages = [
    (config.boot.kernelPackages.callPackage ../../pkgs/ugreen-cs201x.nix { })
  ];
  # The DMI alias loads the module on this model alone. Writing a trigger name
  # does not load its module, and boot.kernelModules is unordered, so the
  # softdep registers netdev before the LEDs appear.
  boot.kernelModules = [ "ugreen-cs201x" ];
  boot.extraModprobeConfig = "softdep ugreen_cs201x pre: ledtrig_netdev";

  services.udev.extraRules = ''
    ACTION=="add", SUBSYSTEM=="leds", KERNEL=="ugreen:rgb:power", ATTR{multi_intensity}="${white}", ATTR{brightness}="255"
    ACTION=="add", SUBSYSTEM=="leds", KERNEL=="ugreen:rgb:lan", ATTR{multi_intensity}="${white}", ATTR{brightness}="255", ATTR{trigger}="netdev", ATTR{device_name}="enp1s0", ATTR{link}="1", ATTR{rx}="1", ATTR{tx}="1"
  ''
  + lib.concatStrings (lib.mapAttrsToList bayRules bays);
}
