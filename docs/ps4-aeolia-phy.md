# Optional original PS4 Aeolia PHY polling experiment

This is a separate, disabled-by-default contingency for an original 2013 PS4
whose Aeolia Ethernet PHY interrupts prevent reliable wired operation. It is
not a hardware-qualified fix. The ordinary universal kernel and boot bundle
retain their existing derivations; ordinary host configurations do not select this kernel.
No activation, USB writing, firmware update or console reboot is performed.

## Exact source and behavior

The base is PR 819 commit `326941685e1fb58938da82341ca357afdb8fc2a7`.
The kernel uses upstream Linux 7.2.11 commit
`a2de78ee6ed8bf8cd99d177c74865a6e8c3cb6ea` plus the 176-patch psX series
at `886e35141787c26c2eb5df0558109d3ac35d38ad` and the existing native MTS
adapter. The extra patch is ported from
[JUPI commit 20a5b195](https://github.com/kamdog6414/jupi/blob/20a5b195d3637a07fe2fa272d9c46178c8bb4010/releases/jupi-1.0-20261124/kernel/patches/0001-sky2-aeolia-poll-phy.patch).
Only its watchdog context changes: Linux 7.2.11 uses `timer_container_of`
instead of the donor's `from_timer`. The modified kernel files retain their
GPL licensing; the compile proof carries the kernel's COPYING file.

Polling requires all four conditions: the `aeolia_poll_phy` option, Sony's
Aeolia GbE PCI identity, exactly one port, and the driver's Aeolia MSI flag.
The parameter defaults to false and its sysfs mode is read-only. This build
has `CONFIG_SKY2=y`, so a later attended experiment enables it through the
kernel command line, `sky2.aeolia_poll_phy=1`, rather than a live module reload.
No shipped command line adds that argument.

The driver masks only the PHY1 source in its normal port interrupt mask.
The existing watchdog samples link state approximately once per second and
schedules the PHY work through NAPI. RX/TX status and error interrupts remain
active. The first poll is requested on interface open. Close/restart paths
stop the timer after disabling NAPI; probe initializes it before registering
the single-port netdev. Polling samples current link state as well as the
clear-on-read event latch, allowing recovery after a missed link event.

psX patch `0045-net-sky2-fix-interrupt-storm-on-PS4-Aeolia-CXD90025G.patch`
serves a different purpose: explicit Aeolia IRQ entry masking and NAPI
completion rearming. Those operations remain intact. Polling is an additional
experiment, not evidence that every possible Ethernet stall is solved.

## Separate build targets

Run builds on Strix from a staged checkout, after checking `/nix` has at
least 25 GB free:

```sh
nix build .#ps4-aeolia-phy-compile-check --no-link --print-out-paths
nix build .#ps4-universal-aeolia-phy-kernel --no-link --print-out-paths
nix build .#ps4-dummy-aeolia-phy-usb-image --no-link --print-out-paths
```

The first target compiles `drivers/net/ethernet/marvell/sky2.o` with the full
pinned configuration and patch series. It preserves the exact compiled source,
object, configuration and their checksums. This proves driver compilation,
not kernel linking, device probing or network behavior.

The second target builds a complete kernel and matching modules with release
`7.2.11-psx-ps4-dummy-universal3-aeolia-phy1`. Its result belongs with a root
containing that same module tree. Never replace only `bzImage` on an existing
USB installation or combine it with the original universal module directory.
The extra kernel release prevents silent mixing; it does not create a matched
USB root by itself. The third target builds that separate integrated image with the same explicit
`universal-aeolia-phy` selection throughout. Its boot arguments still leave
PHY polling off.

The initial source/compile evidence is in
[`ps4-aeolia-phy-validation.json`](ps4-aeolia-phy-validation.json). Full-kernel
and integrated-image status must be read from that receipt; an evaluated
package output is not proof of a successful build.

## Attended device qualification

Keep the original USB image and TV/keyboard available throughout this work.
First boot and record the ordinary universal image. Confirm the console's
actual PCI identity and southbridge from local diagnostics; country of sale
alone does not select a driver workaround. Record `uname -r`, `lspci -nnk`,
`ethtool -i INTERFACE`, link speed/duplex, `ip -s link`, relevant kernel logs,
and `/proc/interrupts`. Use the same cable and BE550 Ethernet port for every
comparison.

Once an integrated candidate image exists, boot it first with the option
absent. Verify its exact kernel release, matching modules and
`/sys/module/sky2/parameters/aeolia_poll_phy` reporting `N`. A subsequent
attended boot can add only `sky2.aeolia_poll_phy=1`; require the parameter to
report `Y` and verify the Aeolia/MSI/one-port conditions. The parameter value
alone does not prove that the hardware gate matched.

For each state, compare bounded idle interrupt-rate samples, DHCP/address
acquisition, pings to the BE550 and NAS, SSH from the NAS, and small transfer
checksums. While someone remains at the TV, repeat cable removal/reinsertion
and interface down/up, then confirm carrier, address and SSH recover without
a reboot. Capture errors, dropped packets and interrupt counts before and
after each test. Extend to sustained bidirectional transfers only after these
steps pass; monitor the console's thermal state during longer work.

An IRQ storm, wedged link, timeout, kernel warning or failure to recover keeps
the console in attended testing. Save its logs and return to the preserved
original image. Move to the headless closet phase only after independent
recovery and repeated Ethernet reconnect tests pass. No physical test has
been performed by this source/build work.

The existing fleet revision mechanism records source revision and modification
time in every root. Consequently source edits can change a root/image derivation
without selecting a different default kernel. Validation records distinguish
that metadata change from the unchanged default kernel and boot bundle.
