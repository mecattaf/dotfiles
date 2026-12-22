{
  lib,
  fetchFromGitHub,
  makeWrapper,
  pipewire,
  # pods asks for Rust 1.100 (rust-toolchain.toml); the pin's default is 1.99.
  rustPackages_1_100,
}:
# superultrainc/pods: the daemon that owns the AirPods control link (battery,
# noise modes, ear detection, a microphone without the call profile). MIT.
# Adapted from upstream's packaging/nix/package.nix at this tag; the GNOME
# extension and Plasma widget are left out. Not nixpkgs' `pods`, which is a
# Podman front end.
rustPackages_1_100.rustPlatform.buildRustPackage (finalAttrs: {
  pname = "pods";
  version = "1.0.9";

  src = fetchFromGitHub {
    owner = "superultrainc";
    repo = "pods";
    rev = "71396655d4525bfd4d5be42fb8a1a62a7613623a"; # v1.0.9, 2026-12-19
    hash = "sha256-HjE5xph8Vb+PnKeDx8xQqAz03qgkP2goAiUmJSTUk9k=";
  };

  # Vendored copy of ${src}/Cargo.lock, as for zenbook-duo-daemon: evaluation
  # stays store-independent. checks.pods-lock fails if a bump leaves it behind.
  cargoLock.lockFile = ./Cargo.lock;
  cargoBuildFlags = [
    "-p"
    "pods"
  ];

  nativeBuildInputs = [ makeWrapper ];
  buildInputs = [ pipewire ];

  # Protocol parsers and the AAC-ELD and Opus decoders: plain CPU tests. The
  # daemon's own tests need D-Bus, PipeWire and seccomp notifications.
  cargoTestFlags = [
    "-p"
    "pods-proto"
    "-p"
    "pods-aac"
    "-p"
    "pods-opus"
    "-p"
    "pods-mic"
  ];

  # The unit goes under lib/systemd/user: that is where systemd.packages looks.
  postInstall = ''
    wrapProgram "$out/bin/pods" --prefix LD_LIBRARY_PATH : ${lib.makeLibraryPath [ pipewire ]}
    ln -s pods "$out/bin/pods-ctl"
    install -Dm644 -t "$out/share/icons/hicolor/scalable/status" packaging/icons/pods-*-symbolic.svg
    install -Dm644 -t "$out/share/licenses/pods" LICENSE packaging/third-party-licenses.txt
    install -Dm644 packaging/systemd/podsd.service "$out/lib/systemd/user/podsd.service"
    substituteInPlace "$out/lib/systemd/user/podsd.service" \
      --replace-fail '%h/.local/bin/pods' "$out/bin/pods"
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    test "$("$out/bin/pods" --version)" = "pods ${finalAttrs.version}"
    grep -Fx "ExecStart=$out/bin/pods daemon" "$out/lib/systemd/user/podsd.service"
    runHook postInstallCheck
  '';

  meta = {
    description = "AirPods control and microphone capture for Linux";
    homepage = "https://github.com/superultrainc/pods";
    license = lib.licenses.mit;
    mainProgram = "pods";
    platforms = [ "x86_64-linux" ];
  };
})
