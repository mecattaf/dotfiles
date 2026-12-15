# pods-linux (draft, disabled)

pods-linux turns AirPods events (stem press, ear detection, battery, noise
modes) into desktop actions on the Zenbook, including hands-free typing into
the focused window. Its repository is private. This page covers the draft
pieces in dotfiles. They change nothing on any host.

**Status: off.** Speech input is OUT (Tom, 2026-09-30; `AGENTS.md`). Nothing
here enables dictation. The flake's dictation asserts are unchanged. Turning
the service on needs Tom to lift that rule first, and the same change should
revisit those asserts.

## What is here

| Path | What it is |
|---|---|
| `home/pods-linux.nix` | Home Manager module `services.pods-linux`. Imported for the seat in `home/home.nix` so the options exist. `enable` defaults to `false` and no host sets it. |
| `docs/pods-linux/domicile-widget.tsx.snippet` | Manganese bar item (battery, mode, dictation state). **Not imported**: `modules/domicile.nix` bundles exactly one config file, `home/dot_config/domicile/domicile.tsx`, which this change does not edit. |

## The module

- `package` defaults to `null`, and an assertion requires it when `enable`
  is true. pods-linux is deliberately **not a flake input**, so evaluating any
  host never needs the private repository.
- `backend` is `pods` (the default: a client of the pods daemon,
  `podsd.service`), `aap` (opens the AirPods link itself; services.pods must
  then be off) or `fake` (demos).
- `settings` is written to `~/.config/pods-linux/config.toml`.
- With `enable = true` it adds `pods-linux.service`, a hardened user service
  ordered after `graphical-session.target` (and after `podsd.service` for the
  `pods` backend).

Neither pods (superultrainc/pods, `services.pods`) nor WirePlumber settings are
part of this change. Adopting pods without dictation is a separate stage-2
change, kept in Tom's notes and not in this branch.

A later enable, once the rule is lifted, would look like this (shape only):

```nix
services.pods-linux = {
  enable = true;
  package = pkgs.pods-linux; # from wherever Tom chooses to package it
  settings = {
    press.long = "none";
    dictation = {
      confirm = "auto";
      timeout_s = 0;
      inject = "domicile";
      source = "auto";
    };
    asr.kind = "mock";
  };
};
```

## The widget

To try the widget, paste the `Pods` component from the snippet into
`domicile.tsx` and add it to the bar:

```tsx
export const Shell = runManganese({
  bar: { ...DEFAULT_BAR, right: [<Pods key="pods" />, ...DEFAULT_BAR.right] },
  keybindings: { keybindings },
});
```

It reads pods' D-Bus object and `pods-linux watch --json`. It never shows the
pending transcript in the bar, which can appear in a screen share. It has not
been type-checked against the pinned Domicile SDK.

## Checks

Only `nix-instantiate --parse` was run on the changed `.nix` files. Nothing
was evaluated, built or switched.
