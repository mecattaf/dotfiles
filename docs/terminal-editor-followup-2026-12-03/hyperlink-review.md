# Independent Kitty / HTML / scrollback review — 3 December 2026

Read-only review requested by the root agent after the editor-handoff research. No Zenbook contact, browser launch, live terminal input, clipboard access, Serve route change or agency implementation audit. Inspected installed Kitty0.50.0 source, current dotfiles, native Domicile source and readonly NAS `tailscale serve status --json`.

## Supported simple path

For NAS HTML that should open in the Zenbook's Domicile browser, the clean path is:

1. Keep the HTML and required assets together in a deliberately selected NAS snapshot directory.
2. Use **native Tailscale Serve static-file/directory serving** to give that snapshot an actual tailnet HTTP(S) URL. A running application that needs its own backend instead uses Serve's existing proxy mode.
3. Emit/click that **HTTP(S) URL**, rather than a remote `file://nas/...` link.
4. On the physical client, invoke the **actual native Domicile browser route**, accounting for the fleet's external-browser wrappers. Do not rely on the current XDG HTML/browser defaults, which intentionally select Chrome.

This needs no new custom HTTP server for a static snapshot, no per-file SSH download, no hc filesystem transport, and no global browser-default change. A selected preview URL can be treated specially while ordinary browser links keep their established routing. The NAS file remains on NAS; the browser reads it through Tailscale. Offline browser access is a separate caching/copy concern, not promised by this path.

## Kitty0.50: why a remote file hyperlink is a different operation

Installed [window.py:1519](/nix/store/gkd0gzjsjyql45awkrda8xc4nqflb4qn-kitty-0.50.0/lib/kitty/kitty/window.py:1519) performs this order:

- An existing per-window `open_url_handler` can claim a link first.
- For an actual OSC8 hyperlink (`hyperlink_id !=0`), a `file:` URL with a foreign authority is intercepted as a **remote file**.
- It calls `handle_remote_file(...)` and returns before ordinary `Boss.open_url`, `open-actions.conf` or the `open_url_with` fallback.
- [handle_remote_file:1570](/nix/store/gkd0gzjsjyql45awkrda8xc4nqflb4qn-kitty-0.50.0/lib/kitty/kitty/window.py:1570) recovers SSH connection metadata from the SSH kitten or foreground command line. The [parser](/nix/store/gkd0gzjsjyql45awkrda8xc4nqflb4qn-kitty-0.50.0/lib/kitty/kittens/ssh/utils.py:310) searches specifically for an `ssh`/`ssh.exe` executable. A native `hc ... attach` foreground command does not provide it; the code reports “No SSH connection data found”.

Therefore **an `open-actions.conf` rule alone cannot rewrite every OSC8 remote-file link before this interception**. A plain detected `file://...` string without an OSC8 hyperlink id can reach the ordinary actions path; these two cases must not be conflated.

Kitty's official [Remote files documentation](https://sw.kovidgoyal.net/kitty/kittens/remote_file/) describes downloading/opening/editing files from an SSH session, with local edits transferred back. It recommends the SSH kitten for connection detection. That feature is useful when that operation is wanted, but it does not turn a single downloaded HTML file into a NAS web site with all relative assets. It is not a reason to put SSH back around hc.

The normal [Boss.open_url:3087](/nix/store/gkd0gzjsjyql45awkrda8xc4nqflb4qn-kitty-0.50.0/lib/kitty/kitty/boss.py:3087) path does consult open-actions, then uses `open_url_with`. Official [open-actions documentation](https://sw.kovidgoyal.net/kitty/open_actions/) supports protocol/URL/extension/path matching and passes the URL as an argument. An actual preview HTTP(S) URL reaches this ordinary path without the remote-file detour.

Do not silently remove the remote authority from an NAS path and treat it as a client-local filename. Both hosts have `/home/tom`, which makes a wrong-host open especially easy to conceal. Conversely `file://localhost/...` emitted on NAS is not proof the path exists on the physical client.

## The Domicile wrapper trap

Current [domicile-route](/home/tom/mecattaf/dotfiles/home/dot_local/bin/domicile-route:1) redirects exactly `domicile open TARGET` to `desktop-open`. The latter sends HTTP(S) to `desktop-web`, while GIO handles files. Current [domicile-apps.nix](/home/tom/mecattaf/dotfiles/modules/domicile-apps.nix:14) also sets BROWSER and HTTP/HTTPS/HTML MIME defaults to Chrome.

There is a second wrapper **inside the physical-session package**, not at the exported system binary. [modules/domicile.nix:126](/home/tom/mecattaf/dotfiles/modules/domicile.nix:126) creates `routedDomicile`, whose `bin/domicile` redirects the same exact-two-argument form and keeps native `bin/domicile-real` beside it. [The physical-session exec](/home/tom/mecattaf/dotfiles/modules/domicile.nix:259) uses that routed package, but [environment.systemPackages/programs.domicile](/home/tom/mecattaf/dotfiles/modules/domicile.nix:332) do not export it as the system Domicile package.

**Correction after reconciling the built candidate:** its `/run/current-system/sw/bin/domicile` points directly to `/nix/store/7k90c0gjk2hwbafpl8hn5bjkma2pb87g-domicile-0.0.0/bin/domicile`, the upstream launcher. There is no `/run/current-system/sw/bin/domicile-real`. Thus the absolute **`/run/current-system/sw/bin/domicile open https://...` is a valid native-browser bypass in this candidate**. My initial inference that the routed package also occupied that system path was wrong; the existence of the derivation alone did not establish its export. Bare PATH `domicile-route` remains redirected, as do calls explicitly using the internal routed package's bare `open` form.

Native source establishes the available intentional routes:

| Invocation / target | Native behavior |
| --- | --- |
| `/run/current-system/sw/bin/domicile open https://...` in the built candidate | The exported upstream launcher opens a Domicile browser window, independent of MIME defaults. No system `domicile-real` command is exported. |
| Explicit internal `${routedDomicile}/bin/domicile-real open https://...` | Also native, but this sibling exists only inside the physical-session package; it is unnecessary for the supported absolute system-binary route. |
| `domicile open --app https://...` | Both current exact-two-argument wrappers leave this form alone; native Domicile opens an app-style browser window without its address bar. This is a deliberate UX choice, not identical to ordinary browsing. |
| Native bare `open /client/path/file.html` or `file:///client/path/file.html` | MIME-driven file opening; current HTML default is Chrome. Bypassing the shell wrapper alone does not force local HTML into native browsing. |
| `domicile open --app /client/path/file.html` | Native app-window address, since `.html`/`.htm` are web pages rather than app modules. |
| `open --profile PROFILE https://...` | Native web browsing in a configured profile; the profile must actually exist. |
| `open --profile PROFILE local-file.html` | Errors: profile is for a web address, not a local file opener. |

Proof: [native open.rs](/tmp/domicile-candidate-20261202/platform/core/launch/src/open.rs:181), [opened() in bin/domicile.rs](/tmp/domicile-candidate-20261202/platform/core/launch/src/bin/domicile.rs:533), [native app_opening()](/tmp/domicile-candidate-20261202/platform/core/launch/src/open.rs:83), [CLI reference](/tmp/domicile-candidate-20261202/docs/CLI.md:78). Actual launch/window behavior still needs isolated desktop qualification when implementing the client helper.

## Existing NAS preview mechanism: retirement is not absence

Fleet source explicitly retired **Caddy private artifact hosting and its reaper** on November8: [artifacts.nix](/home/tom/mecattaf/dotfiles/modules/artifacts.nix:1), [artifacts-defaults.nix](/home/tom/mecattaf/dotfiles/modules/artifacts-defaults.nix:1). That is not proof Tailscale Serve has no static mounts.

Readonly runtime status at approximately12:17UTC shows native Serve static file/directory handlers still configured:

- HTTPS8444 has several `/artifacts/<name>/` snapshot directories, `/drain/`, documentation mounts and a few individual HTML files.
- HTTPS80 has three `/artifacts/<name>/` directories.
- The8444 root `/` is a separate proxy to local port3080.
-8445 is a raw TCP forward to local8446, not a spare static preview origin.

No route was modified or content read. These runtime handlers can be persisted legacy state and are not, by themselves, a clean fleet-owned generic preview contract. [NAS tailscale.nix](/home/tom/mecattaf/dotfiles/hosts/nas/tailscale.nix:21) specifically says never reset Serve/Funnel and preserve the existing root8444 proxy; it declares the drain directory separately.

Official [Tailscale Serve CLI documentation](https://tailscale.com/docs/reference/tailscale-cli/serve) confirms built-in file/directory targets, `--set-path`, HTTPS ports, background persistence and selective `off`. Directory mounts list their contents; on Linux static file serving is configured with root authority. No custom Python/Caddy server is necessary for that mode. New work should own its own selected mount, not reset or replace the existing Serve configuration.

An active HTML preview should not automatically be mounted under the existing app's8444 origin. A different path is still the same browser origin and allows same-origin script access to that app's responses. A deliberately separate preview origin/port removes that immediate same-origin read relationship; cookies are not port-scoped, so stronger isolation may also require a distinct hostname/profile depending on the actual app. This is a concrete routing choice because the existing root proxy is present, not a hypothetical generic security checklist.

The available md-artifact skill is stale on this point: it still describes private Caddy/tailnet publication and a publish-artifact skill, while the actual [artifact-view.nix](/home/tom/mecattaf/dotfiles/pkgs/artifact-view.nix:1) explicitly rejects private slugs and opens local snapshots or explicit URLs in Chrome. It is not an existing automatic NAS-to-client Domicile preview router. Preserve its useful snapshot principle, but do not infer a live publishing plane or native browser route from the skill prose.

## HTML assets and origins

- A self-contained single HTML file can be served directly. A document with relative images, CSS, fonts, scripts or fetch targets needs its **asset directory**, not just the HTML file downloaded by a remote-file helper.
- Use a URL with the correct trailing slash for a directory. Relative `assets/...` paths work when the directory tree is preserved. Root-absolute `/assets/...` paths refer to the origin root, so a prefixed mount requires the build's base path to match, or a root-mounted dedicated origin. A path prefix is not an asset rewrite engine.
- A static SPA may need deep-link fallback behavior beyond a basic file server. Use the application's existing backend/dev server and native Serve proxy when it actually needs that behavior, rather than inventing a general server for every report.
- Publish a selected snapshot/export directory. Do not map all NAS `/home/tom` into a generic browser root just to make arbitrary terminal paths clickable.

## Local Kitty scrollback remains local

The existing seat-only [Home Manager fragment](/home/tom/mecattaf/dotfiles/home/home.nix:145) points at the Nix-store kitty-scrollback.nvim kitten. Current [Kitty bindings](/home/tom/mecattaf/dotfiles/home/dot_config/kitty/kitty.conf:163) retain full scrollback, last command and clicked-command views.

Inspected plugin9.2.1 [Python launcher](/nix/store/yxgr7dvddv42a88m1cc6nc1hz7gbq04j-vimplugin-kitty-scrollback.nvim-9.2.1/python/kitty_scrollback_nvim.py:151) finds **local nvim** and launches a local Kitty overlay with `KITTY_SCROLLBACK_NVIM=true`; it does not invoke NAS `vi`, `nvim-remote` or hc. [Its Lua](/nix/store/yxgr7dvddv42a88m1cc6nc1hz7gbq04j-vimplugin-kitty-scrollback.nvim-9.2.1/lua/kitty-scrollback/launch.lua:315) requests local Kitty `get-text --ansi --extent=all` and feeds a local terminal buffer. That architecture remains sensible for instant local scrollback inspection, even while ordinary editing moves to a direct remote UI.

Last-command behavior was subsequently qualified in a private Strix runtime, described below. Fresh fish command boundaries survive native hc without Kitty's injected shell script, but historical command delimiters were absent from the hc reattach repaint. The current source also does not establish that a hyperlink activated inside Nvim scrollback takes the same route as clicking an OSC8 link in the original Kitty screen. The installed Nvim0.12.4 `vim.ui.open()` selects local `xdg-open` on Linux; existing MIME defaults lead to Chrome. No custom host-aware `gx`/TermRequest handler was found in the user's Nvim config or this plugin. A buffer-local opener can be considered later, but it is not already a NAS-file router.

Modern native harness exports are an additional simplification: Codex0.169 source and official [commands](https://learn.chatgpt.com/docs/developer-commands#export-a-conversation-with-export) support `/export session.md`; Claude [commands](https://code.claude.com/docs/en/commands) support `/export filename` and2.1.327+ refuses overwriting an existing file. Such a selected export can be opened by ordinary direct remote Nvim without resurrecting a second-harness snapshot viewer. Claude fullscreen `Ctrl+O` then `[` can deliberately write the full conversation into terminal scrollback; this does not increase hc/Kitty's retained history limits.

## Remaining qualification

The supported browser path is straightforward once a private preview URL exists. The unresolved seams are ownership of a selected Serve preview mount/origin, wiring the opener to the existing absolute native system-binary route instead of the bare PATH redirect, and host-aware NAS file-link routing before Kitty's OSC8 remote-file branch. No second system-level Domicile wrapper needs removing. The current source gives no basis to say the whole preview workflow is already implemented end to end. Preserve local scrollback and use actual preview URLs now; scope automatic remote path conversion as later integration work.

## Measured command-marker behavior through native hc

Executed only on Strix through `runtime-test`, with private HOME/config/runtime/state, a private hc0.1.22 core, and a throwaway fish PTY. No NAS live station or Zenbook was used. The exact NAS fish4.7.1 store closure was already cached on Strix and was used for the final run; Strix fish4.8.1 gave the same result. Neither `KITTY_SHELL_INTEGRATION` nor `KITTY_FISH_XDG_DATA_DIR` was present.

| Captured output phase, exact fish4.7.1 | OSC133 A / B / C / D | OSC7 |
| --- | --- | --- |
| Initial attach repaint | 0 / 0 / 0 / 0 | 1 |
| Fresh command while attached | 1 / 1 / 1 / 1 | 1 |
| Reattach repaint in a new UI | 0 / 0 / 0 / 0 | 1 |
| Fresh command after reattach | 1 / 1 / 1 / 1 | 1 |

Evidence: [exact NAS-version result](/tmp/dotfiles-followup-20261203/hc-osc133-results-nas-fish471.json:1), [probe](/tmp/dotfiles-followup-20261203/hc-osc133-probe.py:1), and [raw byte fixtures](/tmp/dotfiles-followup-20261203/osc133-y9zx4cv2/result.json:1). Exact fish4.7.1 [terminal.rs](https://github.com/fish-shell/fish-shell/blob/4.7.1/src/terminal.rs#L186) natively emits OSC133 A/B/C/D; Kitty's injected fish script even documents avoiding duplicate marking for modern fish. Therefore absent SSH-kitten injection is not itself a reason to add another shell wrapper or custom prompt hooks.

The captured bytes were then fed to **actual Kitty0.50.0's headless Screen parser**, using its native `cmd_output()` helper, the same helper backing `get-text --extent=last_cmd_output`. This was a real parser check without a GUI:

- After a live command, last-command output was exactly `HC_LIVE_PROBE_OUTPUT`.
- A fresh Kitty screen receiving the reattach repaint retained that output in full text, but last-command output included the **whole repainted prompt + typed command + output + prompt**, instead of only the command's output.
- After the next live command, last-command output was exactly `HC_AFTER_REATTACH_OUTPUT` again.
- Feeding the repaint into the existing parser produced the same broad fallback in this fixture. Do not generalize that to every existing Kitty window/history shape; the producer-side fact is that repaint contains no historical OSC133 delimiters.

Evidence: [Kitty parser results](/tmp/dotfiles-followup-20261203/kitty-command-marker-results.json:1), [parser fixture](/tmp/dotfiles-followup-20261203/kitty-command-markers.py:1). Explicit error checks were used because Kitty's embedded interpreter strips Python assert statements. The parser logged unsupported reset modes9/1001/66 from hc's broad reset prefix, without a crash; those messages were retained, not suppressed.

One initial direct-fish control lacked terminal-query responses and timed out, so it was not counted as a pass. The final focused hc fixture passed all checks and explicitly stopped its private core. A first parser invocation also exposed Python exec namespace setup, corrected before final qualification. No live-service repair was needed.

An upstream-ready reproduction is therefore narrow: with hc0.1.22 and fish4.7.1, run one printf command while attached; confirm Kitty's last-command selection isolates its output; detach and attach from a fresh terminal; observe that visible history remains but historical command selection now includes surrounding prompt/command text; run a new command and observe selection becomes precise again. Capture raw output: live A/B/C/D markers are present, repaint lacks them. The question for upstream is whether retained-screen paint should reconstruct command-region metadata or document that history is visual text without that semantic restoration. No external issue was filed.

## Remote cwd: a distinct integration seam

Fish's OSC7 remote cwd survives, including on reattach. The scrollback plugin uses `w.child.foreground_cwd`, which reads the **local** foreground process's cwd via `/proc`, so its own local Nvim overlay is not directly launched in the reported NAS path.

Generic Kitty `--cwd=current`/last-reported launching differs. [CwdRequest](/nix/store/gkd0gzjsjyql45awkrda8xc4nqflb4qn-kitty-0.50.0/lib/kitty/kitty/window.py:171) can prefer OSC7's path at a prompt if `child_is_remote` is false. [child_is_remote](/nix/store/gkd0gzjsjyql45awkrda8xc4nqflb4qn-kitty-0.50.0/lib/kitty/kitty/window.py:2277) recognizes foreground `ssh`, while native hc is a local executable. Thus a generic current-cwd launch can interpret the NAS-reported path as client-local. This is a source-derived risk for future launch integration, not a measured failure of today's scrollback command. Direct native-editor launch should pass an explicit local cwd and carry NAS cwd as remote data, keeping those namespaces separate.
