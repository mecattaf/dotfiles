{
  config,
  lib,
  ...
}:
# Where raw dotfiles come from. The readers (home.nix, herdr-core.nix, nvim.nix,
# agent-tools.nix) build their links with config.lib.rawDotfiles.{link,path}, so
# the choice is made here once. (The guard of the file's name is gone, #942: it
# checked user units that run ~/.local/bin programs, and no enabled one does.)
#
# By default each one is an out-of-store symlink into the checkout at
# `rawDotfiles.repoDir`, never into the flake a switch was taken from. That is
# what makes hot-reload-by-editing work; a switch from another worktree
# therefore delivers only the store half, so bring the checkout to that branch
# first.
#
# IN-STORE HOSTS (`rawDotfiles.inStore`, 2026-10-11). A host that sets it
# carries no checkout at all: every raw dotfile is copied from the flake source
# into the Nix store, so both halves of a switch come from the same rev and the
# deploy is the only update path. The client sets it (hosts/client/default.nix,
# Tom: "i dnt need here" about ~/dotfiles and ~/mecattaf on the thin client).
# Hot-reload by editing is given up on such a host; nothing there writes into
# the raw tree at runtime.
let
  cfg = config.rawDotfiles;
  # `p` is relative to home/ in this repository.
  inStoreSource = p: ./. + "/${p}";
in
{
  options.rawDotfiles = {
    inStore = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Copy every raw dotfile from the flake source into the Nix store instead
        of linking it out of store into `repoDir`. The host then needs no
        checkout, and a switch or deploy is its only update path.
      '';
    };
    repoDir = lib.mkOption {
      type = lib.types.str;
      default = "${config.home.homeDirectory}/mecattaf/dotfiles";
      readOnly = true;
      description = "The checkout every raw dotfile links into (not the flake source).";
    };
  };

  # link: a Home Manager `source` for one raw file or directory.
  # path: the same thing as an absolute path string (a .desktop Icon=).
  config.lib.rawDotfiles = {
    link =
      p:
      if cfg.inStore then
        inStoreSource p
      else
        config.lib.file.mkOutOfStoreSymlink "${cfg.repoDir}/home/${p}";
    path = p: if cfg.inStore then "${inStoreSource p}" else "${cfg.repoDir}/home/${p}";
  };
}
