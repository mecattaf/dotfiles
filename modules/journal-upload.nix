{ lan, ... }:
# Fleet journald substrate, sender side (issue #135, workstream 1). Star
# topology; senders are the STRIX HALO BOXES ONLY (Tom's ruling 2026-08-21:
# strix + worker live in the same room as the NAS. The rule was written
# to exclude the de-facto mobile zenbook-duo — a roaming laptop streaming its
# journal home over arbitrary networks is the wrong trade — and that host left
# the fleet on 2026-08-30, but the rule stands for any future mobile member).
# When hosts/worker lands, it gets this same sender module.
# Plaintext over the LAN (settled decision — nixpkgs systemd has no GnuTLS;
# same trust domain as NFSv4 on the same segment).
{
  services.journald.upload = {
    enable = true;
    # The NAS's LAN identity (2026-08-20 rewire). During the transition it was
    # reachable at this same address over both the /30 cable and the BE550
    # LAN, so the physical move never touched this line; the cable retired
    # 2026-08-21 (#264).
    settings.Upload.URL = "http://${lan.nas}:19532";
  };

  # A failed uploader writes a failure marker like any other unit. The daily
  # reconnect when journald-remote rotates its file marks too, and the
  # reconciler clears that within minutes; an upload loss keeps coming back.
  # This unit was once exempt, and 2,749 failures passed unseen (#926).

  # The local journal stays persistent and bounded (#135, closing #133 item
  # 4 for journald): volatile storage would lose the final pre-lockup window
  # in an mt7925e-class hard freeze — the exact forensic case that motivates
  # the whole substrate. 4G ≈ 80 days at the measured ~50MB/day.
  services.journald.settings.Journal = {
    Storage = "persistent";
    SystemMaxUse = "4G";
  };
}
