let
  fleet = builtins.getFlake "path:/tmp/dotfiles-combined-qualification-v2-20261203";
  pkgs = fleet.nixosConfigurations.client.pkgs;
in
pkgs.rustPlatform.buildRustPackage {
  pname = "clipvault-linked-sqlite-proof";
  version = "1.3.0";
  src = /tmp/clipboard-selection-20261203/src;
  cargoLock.lockFile = /tmp/clipboard-selection-20261203/src/Cargo.lock;
  nativeBuildInputs = [ pkgs.pkg-config ];
  buildInputs = [ pkgs.sqlite ];
  env.LIBSQLITE3_SYS_USE_PKG_CONFIG = "1";
  preCheck = ''
    export HOME="$TMPDIR/clipvault-proof-home"
    mkdir -p "$HOME"
  '';
}
