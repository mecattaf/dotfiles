# dotfiles

NixOS and Home Manager for the NAS, Strix compute host, Zenbook and PS4.

Start with [AGENTS.md](AGENTS.md) and the [task index](docs/README.md).
The [flake](flake.nix) connects [hosts](hosts/default.nix), [profiles](profiles/), [packages](pkgs/default.nix) and [checks](checks/default.nix). Evaluate the model gallery directly from it.

```sh
nix eval --json .#lib.modelGallery
```

Use `git log -p -- path/to/file` for rationale. Earlier [decisions](https://github.com/mecattaf/dotfiles/blob/d663fa47b3059c0a0954197c6a0f070037a0600e/DECISIONS.md) and [operating notes](https://github.com/mecattaf/dotfiles/tree/2bbdefe4dcedd80ec36b298144d45bfe16af4f4c/docs) remain in Git.
