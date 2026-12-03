# Combined native terminal/editor candidate

3 December 2026. Additional integration check at the end of the requested
40-minute research pass. No merge into main, activation, Zenbook transport
change or live terminal/core restart.

Source is preserved on branch
`qualification/native-terminal-editor-20261203`, commit
`429af7976ed4f9e52948fa163188d09fd3871018`, tree
`c2eba42cbb103fb6b5fbff85e7c466d915fe1ba9`.

It combines PR829 at `cf011942`, native hc PR826 at `b238b6a4`, and native
Nvim PR818 at `8540e24c`. Pairwise merges against PR829 were clean, but the
three-way combination exposed overlapping older/newer transport work.

Four transport conflicts were resolved in favor of qualified PR826:

- `home/dot_local/bin/domicile-terminal`: retain local native hc attachment,
  not PR818's older outer interactive SSH launcher.
- `home/dot_local/bin/hc-paste-image`: retain current native station metadata.
- `home/dot_config/kitty/ssh.conf`: retain correct description of that route.
- `docs/hc-paste-image.md`: retain current transport documentation.

The first build exposed a fifth integration detail: Git had auto-merged older
PR818 outer-SSH/reconnect tests into the native launcher suite. It failed with
12 errors and one assertion failure, calling removed Python helper methods.
That failure is retained, not counted as a pass. The second candidate preserves
the complete PR826 native transport test directory; no new native Nvim runtime
assertion was removed, since those obsolete cases exercised the superseded
outer-SSH implementation. Nvim-specific tests/configuration remain from PR818.

The native adapter and options files are byte-identical to the files used in
the successful runtime disconnect/clipboard probes. The native fish function
also matches its checked-in/tested implementation. This preserves the useful
qualification boundary without pretending a mechanical merge is runtime proof.

Both build attempts ran on strix-coordinator after checking `/nix` free space
(447 GB and 444 GB respectively). The build command selected the full client
system plus hc-station, nas-agent-host and fleet-roles checks. No NAS compile
fallback was used. Exact resolution details are in the adjacent JSON receipt.

The combined source still carries PR818's old Kitty overlay presentation.
A separate editor OS window and Domicile warm switching remain deliberate
presentation work. The managed GUI path, physical Intel/Wi-Fi seat, clipboard
history integration and real image paste are not qualified by a successful
Nix build. Adopt the NAS `hc-station connect` helper before its client launcher.

Build PASS at approximately 12:43 UTC. The complete client system and all three
selected checks were realised successfully. Outputs:

- `/nix/store/fzd4hyzlpyxxn278s9w3rhay9z8dbzvy-nixos-system-client-26.11.20260723.e2587ca`
- `/nix/store/mly3zc2f264pbx70mwq7wgz00m82qcw4-hc-station`
- `/nix/store/4s284k1qgmrqf93crw58fpf9akh0vbv2-nas-agent-host`
- `/nix/store/00wwrcfi635lify4j74ha5fpb8qlrhwc-fleet-roles`

Full `nix flake check --no-build` on the combined source also passed at
approximately 12:44 UTC. This evaluates all declared checks; it does not claim
every check derivation was built. The selected realised checks above and the
complete client closure are the actual build scope.

