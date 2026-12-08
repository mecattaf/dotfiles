# Navidrome scan-status fix receipt — 3 December 2026

Branch: `fix/navidrome-scan-status`

Commit: [`773c8624b1b3f23d4993a3c9ca172bd3bd09a070`](https://github.com/mecattaf/dotfiles/commit/773c8624b1b3f23d4993a3c9ca172bd3bd09a070)

Base: freshly fetched `origin/main`, `c8cfe3a3753f4d40ea3c8c1a98accb29e9378d64`.

Worktree: `/tmp/dotfiles-navidrome-scan-20261203`, clean after commit/push. The branch is pushed and remote HEAD was verified. Root will create the PR.

The helper previously printed completion when status retrieval timed out, Subsonic reported an API error, or valid pretty JSON said the scan was still running. The focused two-file change checks curl results and HTTP errors, checks Subsonic's success envelope, and reads typed scan state/count through the already installed jq. curl's native parameter encoding also preserves credential argument boundaries. A completed scan carrying Navidrome's native error field is rejected as failure. The success text, `--full` behavior, 120-second request timeout and five-second poll interval remain unchanged. No server scanning policy changed.

Changed files:

- `home/dot_config/fish/functions/navidrome-scan.fish`: 26 added / 8 removed lines.
- `tests/navidrome-scan/test_scan.py`: durable standalone regression suite; instructions at its top require `runtime-test`.

Primary contract checked against pinned Navidrome **0.63.2**: [response struct](https://github.com/navidrome/navidrome/blob/v0.63.2/server/subsonic/responses/responses.go), [scan handler](https://github.com/navidrome/navidrome/blob/v0.63.2/server/subsonic/library_scanning.go). `scanning` and `count` are always emitted, including zero tracks; `error` is optional. [Subsonic API](https://www.subsonic.org/pages/api.jsp), [curl failure handling](https://curl.se/docs/manpage.html#--fail-with-body). NAS curl 8.21.0 supports the selected native flags; jq 1.8.2 is already installed.

## Validation

Both runs used Strix, target-side `/home/tom/.local/bin/runtime-test`, private dummy credentials and fake curl/sleep executables. The complete inspected standalone function was sourced, replacing only the credential path. Fixtures made no API/network requests or real credential accesses. The suite asserts the bwrap PID namespace and absent live user-manager socket before running.

| Runtime | Result | Receipt |
|---|---|---|
| Exact installed NAS Fish 4.7.1, executed on Strix | 8 tests / 17 fixture cases pass, 0.990s test time | [log](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/navidrome-scan-fixed-fish471.log) |
| Strix Fish 4.8.1 | 8 tests / 17 fixture cases pass, 0.971s test time | [log](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/navidrome-scan-fixed-fish481.log) |

Cases cover full/quick completion, zero tracks, pretty running→complete polling, timeout and HTTP failure at either request, API failure at either request, invalid/empty JSON, missing/wrongly typed scan fields, invalid count and reported scanner error. Failure cases require a nonzero result and absence of success text; start failures must stop before status polling. Test times are fixture execution times, **not service latency measurements**.

Reproduce after staging the two files at `/tmp/navidrome-scan-fix-20261203` on Strix:

```sh
fleet-exec strix-coordinator --cwd /tmp/navidrome-scan-fix-20261203 -- \
  /home/tom/.local/bin/runtime-test -- env \
  FISH=/nix/store/6g2ay7arcjrp8rfib9ppnpb7gy7xzaax-fish-4.7.1/bin/fish \
  python3 tests/navidrome-scan/test_scan.py -v
fleet-exec strix-coordinator --cwd /tmp/navidrome-scan-fix-20261203 -- \
  /home/tom/.local/bin/runtime-test -- env FISH=/run/current-system/sw/bin/fish \
  python3 tests/navidrome-scan/test_scan.py -v
```

`git diff --check`, Fish syntax checking and Python compilation also passed. No Nix configuration changed or build was needed. No production service, Zenbook, scanner, printer, compositor, user manager or core was contacted/restarted/activated. Canonical's concurrent user modification and four untracked bin programs remain untouched. Earlier audit/reproduction reports are preserved.

Before pushing, `gh api user --jq .login` returned exactly `mecattaf`; push used `gh auth git-credential`, without changing global credentials. Local author/committer are Thomas Mecattaf with `105132455+mecattaf@users.noreply.github.com`; GitHub's resulting commit resolves **both author and committer to `mecattaf`**. Remote branch SHA exactly equals the commit above.

Source SHA-256:

```text
1e2c5e1b5e77c5478167dbf189b069ad3c37df2f41525a2180a98d9d9bd14f1c  home/dot_config/fish/functions/navidrome-scan.fish
ced09873047dd36d65743fffd0f6cdb700562d3211ac6d4054fd134602b0fb13  tests/navidrome-scan/test_scan.py
860147f373a58f71cb85bfe50e1372ff00e5c7b79ddda739502258da4f30f8ac  navidrome-scan-fixed-fish471.log
e3d35e5d0fae44a4b62a831a2ebc35851425d320ebe8fa8f13fc05f0286e748e  navidrome-scan-fixed-fish481.log
```
