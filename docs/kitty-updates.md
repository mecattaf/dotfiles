# Update Kitty

Change [the source recipe](../pkgs/kitty.nix). Verify the release tag, source-tree hash and Go vendor hash separately. Inspect the selected Go and shader toolchains, the procfs fallback patch and the host package's test hooks. Preserve sandbox coverage on both the NAS and client package sets.

Check [agency-kitty compatibility](../pkgs/agency-kitty/source/docs/MAINTENANCE.md) before allowing a new version. Run isolated tests, then verify actual selection, drag and attachment behavior only in an agreed seat test. A source build cannot establish those interactions.
