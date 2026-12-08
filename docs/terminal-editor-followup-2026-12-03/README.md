# Follow-up evidence, 3 December 2026

> The generated evidence (`receipts/`, `probes/`, `fixture-inputs/`, `SHA256SUMS.json`) is no longer in
> the tree. It stays in Git history at commit
> [3b6ff0a1](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/terminal-editor-followup-2026-12-03), and
> the links below point there.

Start with the [consolidated findings](../terminal-editor-followup-2026-12-03.md).
The requested additional research window began at 12:02:01 UTC. This directory
archives the research and selected synthetic receipts; it is not deployed code
or an automatic test suite. No credentials, real clipboard payloads, private
SSH keys, user recordings or live harness transcripts are included.

| Report | Scope |
| --- | --- |
| [Native Nvim disconnects](nvim-disconnect.md) | Named/unnamed dirty buffers, visible input, reconnect and swap recovery |
| [Native Nvim clipboard](nvim-native-clipboard.md) | Yank/delete, cached put, client paste and synthetic clipboard reads |
| [Clipboard history](clipboard-offline-sync.md) | Existing tools, release limits, snapshot contention, retention and resources |
| [Editor handoff](editor-handoff.md) | Original decisions, current Claude/Codex contracts and Domicile warm views |
| [Hyperlinks and scrollback](hyperlink-review.md) | Native preview/opener route, remote file identity, OSC133 and cwd |
| [Implementation review](simplification-independent-review.md) | Independent source review of the fish/Atuin/Huion commit |
| [Native image-paste gap](native-image-paste-gap.md) | Existing SSH upload versus native hc put, with size/lifetime differences |
| [Combined qualification](combined-native-qualification.md) | Reconciled native transport/editor source and complete client build |

`receipts/` contains JSON measurements and synthetic terminal bytes/results.
`probes/` preserves the exact experimental scripts, including assumptions and
machine-specific paths; these should not be run as ordinary commands on the
NAS. Some early fixture attempts failed and were corrected; the reports explain
those failures and do not count them as successful qualification.

Run runtime-sensitive probes only on Strix through target-side `runtime-test`.
The native Nvim probes require the exact already-built Nvim/Kitten/OpenSSH
closures, and the original source staging path
`/tmp/dotfiles-efficiency-audit-20261203/native-source`. Two required native
adapter/options files are preserved under `fixture-inputs/home/`, byte-identical
to PR818 commit `8540e24cc7e0514051431d200795c484df86469b` and the files actually
used on Strix. Stage them at the expected source path before reproducing, or
deliberately adapt the scratch paths and record that adaptation. Do not copy
private generated key directories from past runs.

The Kitty parser probe expects the four captured phases under its original
`/tmp/dotfiles-followup-20261203/osc133-y9zx4cv2` path. Those synthetic bytes
are preserved in `fixture-inputs/osc133/`. It uses Kitty's embedded interpreter;
its meaningful checks use explicit exceptions because that interpreter removes
Python `assert` statements.

Prompt receipts include both Strix fish4.8.1 and the exact installed NAS fish
4.7.1, executed on Strix. They measure manually invoked prompt components;
global interactive prompt-event hooks and network/display latency are outside
that timing. Cliphist resource measurements use post-exec `/proc` observations,
not the test harness's inherited maximum RSS. No idle watcher resource claim is
made where the private compositor lacked data-control support.

The original temporary source paths in the research reports document where
the observations were made. Their selected results are archived here; live
journal references remain read-only original references. Prior transport and
SSH/network audit reports are included to keep the optimization distinct from
the still-unproven onset of the reported regression.

The isolated implementation build/check qualification applies to commit
`42dc12f7`; subsequent commits in PR829 add documentation and evidence only.
A separate candidate at `429af797` reconciles PR818, PR826 and PR829 and passes
the complete client build plus selected checks. It is not an activated fleet
deployment or end-to-end desktop UX qualification. Its report records the
necessary conflict/test resolution and retained initial failure.
