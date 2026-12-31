# Throwaway VMs on the Strix

The NAS has no browser and runs no heavy work. `vm` runs a command, or a browser, in a VM on `strix-coordinator` that exists only for that job. See [the launcher](../pkgs/vm/vm.sh) and [the guest](../pkgs/vm/guest.nix).

## Run a command

`vm -- COMMAND…` copies the current directory to the Strix, runs the command in the copy, prints its output as it comes and exits with its status. Example: `vm -- sh -c 'npm ci && npm test'`.

- In a git checkout only tracked and new files travel. Ignored files and `.git` stay home. Elsewhere the whole directory travels.
- Files come back only through `./out`. Anything else the command writes is thrown away.
- The guest has 8 threads, 16 GiB, Node, pnpm, Bun, Python, uv, Cargo, GCC, Git and Chromium. `CHROME_PATH`, Puppeteer and Playwright already point at that Chromium.
- It has no Nix daemon. Run Nix builds on the Strix directly and fetch outputs with `nix copy`.
- Status 125 means the VM ended before the command did. The time limit is 4 hours.

## Open a browser

`vm browser [PORT]` starts headless Chromium, prints `http://127.0.0.1:PORT` (9222 by default) and holds it until you stop the command. Point Playwright's `connectOverCDP` or any DevTools client at that address. Several can run at once on different ports.

## Limits

- VMs reach the internet and the LAN through the Strix, and `10.0.2.2` is the Strix's own loopback. Use LAN addresses or `.internal` names; the bare host names do not resolve. Only the DevTools port is reachable from outside, over SSH. A page served on NAS loopback is not visible to the browser: serve it on the LAN address, or run server and browser together under `vm --`.
- Each VM may take 16 GiB from the memory Gufo uses. Nothing limits how many run.
- Starting takes about 10 seconds.

## What is left behind

Nothing. The guest's root is in memory. `vm` removes `/tmp/vm-ID` on the Strix when it ends, also after an interrupt or `sudo systemctl kill vm-ID`. If `vm` itself is killed with `kill -9`, the VM runs to its end and the directory stays until `/tmp` is next emptied.

Upstream microvm.nix keeps the state and GC roots of declared VMs and ships no teardown. Here `/var/lib/microvms` sits on scratch, which every boot recreates. `vm` uses none of it.

## Without the launcher

On the Strix, put the job in `DIR/work/.vm/cmd`, then run `cd DIR && /etc/vm/guest/bin/microvm-run`. The output is in `work/.vm/log` and the status in `work/.vm/exit`.

After changing the guest or the launcher, run [the live test](../tests/vm/live.sh) on the NAS. Set `VM_GUEST` to try a guest that is not deployed yet.
