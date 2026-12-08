# Independent SSH transport into the existing native hc core

3 December2026. A focused private Strix proof, not production implementation.
No Zenbook connection, live core access, real clipboard/image content or agent
harness launch. Target-side runtime-test isolated HOME/XDG/runtime/PID/IPC.

The original local native hc machine association and its attached terminal
remained active. A second nonmultiplexed OpenSSH `-T` connection ran native
`herdr-core connect` into the **same** private remote core. It sent native JSON
`hello`, then `terminal.put` for the NAS-local terminal `t1`. The private SSH
forced-command shim only established the isolated environment; it did not stage
the payload through Python. Native hc created the file.

The independent hello returned the same core ID as the existing machine
association. The existing remote core PID9, terminal program PID49 and local
attach PID56 stayed unchanged. There was one machine association and one remote
station throughout; no second core was created.

The upload carried262,144 synthetic bytes, byte-for-byte verified after native
put, under a `.png` filename. These are not a real PNG or a harness import test.
Uploader stdin alone was paced at100,000 wire bytes/sec:349,655 JSON/base64 bytes
took3.519 seconds. The main terminal transport remained an independent live SSH
connection. This is connection/queue isolation, not a simulation of two TCP
connections contending for physical Wi-Fi capacity.

| Echo phase | Samples | Median | p95 | Maximum |
| --- | ---: | ---: | ---: | ---: |
| Before upload | 30 | 3.812ms | 4.901ms | 5.685ms |
| While upload was actually active | 120 | 3.096ms | 3.691ms | 4.117ms |
| After upload | 30 | 3.243ms | 3.478ms | 3.609ms |

This run showed no upload-correlated latency inflation. It does not mean an
upload accelerates typing, prove a statistical performance bound, or eliminate
shared radio/kernel/disk contention in the real fleet. Parent's separate
shared-native-line constrained test found a substantial delay, so choosing the
native file API and choosing which connection carries it are separate decisions.

Native file mode was0644 with a0755 immediate file directory; hc's containing
state roots were0700. This protects access through the private ancestor but is
not byte-for-byte mode parity with the current0600 staging file contract. The
file remained after viewer detach, with the original program still alive. It
was deleted after the terminal was killed and its record removed, confirming
native terminal-owned lifetime.

The first successful trial used the recovery fixture's gated TCP proxy. It had
higher baseline/during medians around18ms and p95 around41ms. The direct SSH
trial removed that unnecessary measurement intermediary; the original receipt
is retained as `independent-native-put-proxy-results.json`, rather than treating
its absolute baseline as native hc latency.

Files: `independent-native-put-probe.py`, `independent-native-put-results.json`,
`independent-native-put-direct-probe.log`. Passing private root on Strix:
`/tmp/dotfiles-next-pass-20261203/hc-recovery-61pqxa5k`. All owned cores,
terminal worker, attach process, independent SSH connection and private SSH
daemon ended through fixture cleanup/namespace exit. Disposable key files were
not copied to NAS. No production transport/helper change was made.
