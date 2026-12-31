{
  lib,
  stdenvNoCC,
  fetchurl,
  installShellFiles,
}:
# Anthropic's API CLI. nixpkgs' `ant` is Apache Ant, which owns the same binary name.
stdenvNoCC.mkDerivation (finalAttrs: {
  pname = "anthropic-cli";
  version = "2.24.0";

  src = fetchurl {
    url = "https://github.com/anthropics/anthropic-cli/releases/download/v${finalAttrs.version}/ant_${finalAttrs.version}_linux_amd64.tar.gz";
    # Matches ant_2.24.0_checksums.txt in the release.
    sha256 = "a1d3c83b8f9de32fb794614616ca75c6e61a3a9dacd403256f666dc174de2a0d";
  };

  sourceRoot = ".";
  nativeBuildInputs = [ installShellFiles ];
  dontConfigure = true;
  dontBuild = true;
  # Upstream ships a static Go binary.
  dontFixup = true;

  installPhase = ''
    runHook preInstall
    install -Dm755 ant $out/bin/ant
    installManPage man/man1/ant.1.gz
    installShellCompletion completions/ant.{bash,fish,zsh}
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    HOME=$TMPDIR $out/bin/ant --version | grep -F ${finalAttrs.version}
    runHook postInstallCheck
  '';

  meta = {
    description = "Command line client for the Claude API";
    homepage = "https://github.com/anthropics/anthropic-cli";
    license = lib.licenses.asl20;
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
    platforms = [ "x86_64-linux" ];
    mainProgram = "ant";
  };
})
