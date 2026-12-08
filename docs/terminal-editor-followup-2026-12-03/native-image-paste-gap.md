# Remaining native hc opportunity: clipboard image upload

Source review, 3 December 2026. No tests, implementation changes, live clipboard access or client contact in this lane. This finding concerns the upload leg of the existing image-paste helper; it is separate from clipboard-history replication and typing-echo latency.

## The current helper still uses a separate upload connection

PR826 uses native hc for terminal attachment, but its [hc-paste-image helper](/tmp/dotfiles-hc-native-20261203/home/dot_local/bin/hc-paste-image:102) uploads image bytes through a separate pinned SSH command running a small Python staging program on NAS. The helper accepts PNG, JPEG, GIF and WebP, with a [32 MiB cap](/tmp/dotfiles-hc-native-20261203/home/dot_local/bin/hc-paste-image:27).

Its staging contract is explicit: `/tmp/hc-paste-<uid>` must be user-owned and mode0700; files are exclusive creations at mode0600, with symlink defenses. These files follow fleet `/tmp` retention and remain after the source terminal/window closes. See [staging implementation](/tmp/dotfiles-hc-native-20261203/home/dot_local/bin/hc-paste-image:39) and [existing lifetime documentation](/tmp/dotfiles-hc-native-20261203/docs/hc-paste-image.md:20).

After upload, it [rechecks the exact Kitty window and NAS terminal identity](/tmp/dotfiles-hc-native-20261203/home/dot_local/bin/hc-paste-image:157), then inserts the returned path as bracketed paste without Enter. No-image cases pass the original Ctrl+V through. Those parts remain useful even if the transfer mechanism changes.

## hc already has the intended image-transfer primitive

The inspected hc0.1.22 [API description](/tmp/hc-native-audit/src/crates/herdr-core/src/api.rs:123) explicitly identifies `terminal.put` as a file for a live terminal's program, including a pasted image. The normal [CLI put command](/tmp/hc-native-audit/src/crates/herdr-core/src/cli.rs:477) reads a local file, calls that API and returns its remote path.

The native bounds and lifetime differ:

- [8 MiB total raw bytes per put](/tmp/hc-native-audit/src/crates/herdr-core/src/put.rs:8), including the chunked path; chunking does not raise this cap.
- [At most1 MiB per piece](/tmp/hc-native-audit/src/crates/herdr-core/src/put.rs:85), beginning at4 KiB and adapting to link timing. Up to16 transfers may be in progress. This is native transfer behavior, not a measured latency guarantee for this fleet.
- Files belong to the terminal record, under its hc state directory; [record removal deletes that directory](/tmp/hc-native-audit/src/crates/herdr-core/src/runtime.rs:852). Detaching a UI is different from deleting its terminal record.
- Transfers require a live terminal. The piecewise path publishes only the completed file and aborts unfinished work when its connection/terminal goes away. The inline and chunked creation paths rely on the core's filesystem context, so preserve the existing ownership/access contract during qualification rather than assuming byte transfer alone establishes parity.

This terminal lifetime is appropriate to evaluate for prompt image attachments. It is precisely why `terminal.put` was rejected for the separate durable clipboard-history archive: history must not belong to one terminal.

## Proposed follow-up

Prefer the native hc put/upload leg for ordinary images that fit its limits, subject to qualification. Keep local clipboard reading, validation, exact window/station identity checks and final bracketed-paste delivery in the existing helper. This does not eliminate the need for client-side integration.

Before changing it, decide the behavior for images above8 MiB and whether any image needs to outlive terminal-record removal or harness resumption. A deliberately retained independent transfer may remain justified for those requirements. Do not silently reduce the current32 MiB acceptance or equate window detach with terminal deletion.

Qualify exact bytes, file access, concurrent terminal traffic, disconnect/partial cleanup, target changes during upload, no-image Ctrl+V passthrough, and real harness attachment import. Current PR826 qualification established image routing metadata, not this native image upload and graphical clipboard path. No replacement was implemented or claimed ready in this audit.
