# Operate the original PS4 from the NAS

The NAS is the always-on host. [Ritiek's NixStation](https://ritiek.github.io/2026/11/14/navigating-linux-on-jailbroken-ps4-remotely/) also separates the companion machine, interactive Sony session and NixOS. His Slim used a Raspberry Pi for Bluetooth power. The CUH-1003A here uses a genuine wireless DS4 or the physical console button. Full-off network wake and unattended menu control remain unverified. A ping can succeed at the Press PS screen.

Use the NAS checkout with this revision. The two flake packages are independent of system activation. They leave the firmware, PS4 disk, firewall and existing [NFS configuration](../hosts/nas/ps4-netroot.nix) unchanged. No Zenbook, PSN or Remote Play setup is needed for the main package.

## One-time setup

* Keep the known PS4 SSH host key for the [static Linux address](../lib/lan.nix) on the NAS. Verify its fingerprint independently before first use. A changed or unknown key stops the check.
* Put the lowercase, colon-separated wired MAC of the verified console in `~/.config/ps4-remote/wired-mac` on the NAS, mode 0600. The value is local to this unit. Keep it out of Git. The program matches the current unexpired dnsmasq lease, then checks the wired neighbor. This detects address reassignment. SSH supplies cryptographic authentication on Linux.
* Keep the existing NAS export, wired route, ventilation and isolated Sony network available throughout. The Linux probe expects the current 6.15.4-crashnt-2 kernel, original Ethernet controller and [NFS root](../lib/ps4-netroot.nix). Requalify those checks if the installation changes.

## One cycle

On a known, running Linux boot, capture the current digest in a NAS terminal.

```bash
before=$(nix run .#ps4-remote -- status)
```

Only after draining the workload and I/O and deciding to shut down, request an ordinary Linux power-off with that exact digest.

```bash
nix run .#ps4-remote -- poweroff "$before"
```

Keep NFS connected. Confirm a dark indicator. Treat a lost SSH connection during shutdown as an unknown outcome. Never retry a power action blindly.

1. Start the console using the wireless PS button or the physical button. For controller-free tests record the first screen before touching the pad.
2. Run `nix run .#ps4-remote -- wait-sony` for the currently leased address. It waits up to 180 seconds for an ICMP response. If the lease has expired or changed, run `sony` after DHCP finishes. Neither command powers on the console.
3. Use the existing attended handoff. Run the following in the same terminal when the transition is underway.

```bash
nix run .#ps4-remote -- wait-linux "$before"
```

The check uses native OpenSSH connection attempts, waits for systemd and requires a different boot digest. The maximum wait is five minutes. A first session without a prior baseline can only use `status` to establish one. A digest covers the canonical lowercase UUID without a trailing newline. A pass establishes management access. Compute admission still needs cooling, driver and workload checks.

## Optional wired Remote Play

[Chiaki-ng](https://chiaki-ng.github.io/chiaki-ng/setup/configuration/) runs in a private NAS display through the installed runtime-test wrapper. Start with `nix run .#ps4-chiaki -- register` only when the owner can register. Use the verified address printed on the terminal. The PS4 needs the matching Account-ID and temporary Add Device code. Keep all credentials in Chiaki. Decline cloud setup for LAN use, disable discovery after setup and choose Do Nothing on disconnect. Prefer a private terminal and avoid sharing logs.

The display uses a private Unix socket, with TCP listening and clipboard exchange disabled. A trusted workstation can forward the printed socket over SSH to a fresh user-only directory and open it with a Unix-socket-capable VNC client. The volume is muted. Keep the NAS process alive independently of the viewer, e.g. in an existing NAS terminal session. No permanent daemon is installed.

After successful registration in the default profile, `nix run .#ps4-chiaki -- stream 'CONSOLE NICKNAME'` uses the stored registration and verified LAN address. The decisive test is a cold console-button start with no DS4 input before Remote Play connects. A closed stream alone cannot distinguish a successful handoff from a crash. Verify with `wait-linux`.
