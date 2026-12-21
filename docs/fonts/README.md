# Font changes

Read [package selection](../../modules/common.nix) and [the builder](../../pkgs/fontbuilder/README.md). Check the configured NAS archive, immutable digest, family names and actual glyph coverage. Preserve original sources and pinned archives. Do not fetch a mutable replacement during an unrelated update.

For a new host, compare the [bootstrap procedure](https://github.com/mecattaf/dotfiles/blob/2bbdefe4dcedd80ec36b298144d45bfe16af4f4c/docs/fonts/nas-and-bootstrap.md) with the current paths first. For prior measurements see [the specimen report](https://github.com/mecattaf/dotfiles/blob/2bbdefe4dcedd80ec36b298144d45bfe16af4f4c/docs/fonts/anthropic-suite.md).

Check the resolved font in the actual application as well as `fc-match`. Verify terminal fallback, icon width, clipping and both theme polarities. Preserve the current terminal session while testing.
