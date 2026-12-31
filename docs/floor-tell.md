# Notify the desk when the floor waits on a person

Off by default. [floor-tell](../home/dot_local/bin/floor-tell) follows the herdr-core document `floor.threads`, which the Agency floor plugin publishes on the brain. When a thread starts waiting on a person, it sends one desktop notification. `person/review` and `person/delivery` stay silent. The same question is told once. It is told again when the thread's `rev` changes, or its state or line when there is no `rev`, or when it stopped waiting and waits again.

To turn it on, set this for the seat's Home Manager user and deploy through [fleet](fleet.md):

```nix
services.floorTell.enable = true;
```

The [module](../home/floor-tell.nix) adds a user service on hosts with the seat role only. The seat's own hc core relays to the brain, so the script asks for the document on the machine named by `services.floorTell.machine` (`nas`, the name `domicile-terminal` registers on first use). Compare with `hc machine ls` on the seat.

- Read `journalctl --user -u floor-tell`. `unknown machine` means the seat has not registered the brain yet: open a NAS terminal once. `absent or another version` means that the floor plugin has not published a version 1 document. Both clear without a restart.
- The unit never starts a core. Without the `hc-core.service` socket it fails and looks again after 30 seconds, as it does when the event stream ends.
- What was told is in `~/.local/state/floor-tell/seen`. Delete the file to be told again about everything that waits.
- Run the `floor-tell` check for changes. It uses stub `hc` and `notify-send`. Never point a test at the live core.
