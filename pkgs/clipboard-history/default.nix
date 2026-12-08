{
  lib,
  stdenvNoCC,
  makeWrapper,
  python3,
  openssh,
}:
stdenvNoCC.mkDerivation {
  pname = "clipboard-history";
  version = "0.1.0";
  dontUnpack = true;
  nativeBuildInputs = [ makeWrapper ];
  installPhase = ''
    install -Dm644 ${./clipboard-history.py} "$out/lib/clipboard-history.py"
    makeWrapper ${python3}/bin/python3 "$out/bin/clipboard-history" \
      --add-flags "$out/lib/clipboard-history.py"
    install -Dm755 ${./replication-ssh.sh} "$out/bin/clipboard-history-ssh"
    substituteInPlace "$out/bin/clipboard-history-ssh" \
      --replace-fail '@ssh@' '${openssh}/bin/ssh' \
      --replace-fail '#!/bin/sh' '#!${stdenvNoCC.shell}'
  '';
  meta = {
    description = "Reactive handoff from local Wayland history to a native SQLite replica";
    platforms = lib.platforms.linux;
    mainProgram = "clipboard-history";
  };
}
