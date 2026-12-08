{
  lib,
  rustPlatform,
  fetchFromGitHub,
  pkg-config,
  sqlite,
}:
assert lib.versionAtLeast sqlite.version "3.51.3";
rustPlatform.buildRustPackage rec {
  pname = "clipvault";
  version = "1.3.0";
  src = fetchFromGitHub {
    owner = "Rolv-Apneseth";
    repo = "clipvault";
    tag = "v${version}";
    hash = "sha256-3KXb+IWthxWm6WsI/EiXOatDZ0Z76fMGL96ZNeRrYSQ=";
  };
  cargoLock.lockFile = "${src}/Cargo.lock";
  nativeBuildInputs = [ pkg-config ];
  buildInputs = [ sqlite ];
  # The release binary bundles 3.51.1. Use the fleet's patched SQLite instead,
  # including for concurrent WAL capture and native database replication.
  env.LIBSQLITE3_SYS_USE_PKG_CONFIG = "1";
  preCheck = ''
    export HOME="$TMPDIR/clipvault-test-home"
    mkdir -p "$HOME"
  '';
  meta = {
    description = "Wayland clipboard history with a SQLite backend";
    homepage = "https://github.com/Rolv-Apneseth/clipvault";
    license = lib.licenses.agpl3Only;
    platforms = lib.platforms.linux;
    mainProgram = "clipvault";
  };
}
