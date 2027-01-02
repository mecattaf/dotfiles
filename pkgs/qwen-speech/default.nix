{
  lib,
  stdenvNoCC,
  python3,
  makeWrapper,
  openssh,
  pipewire,
}:
stdenvNoCC.mkDerivation {
  pname = "qwen-speech";
  version = "0.1.0";
  src = ./.;
  nativeBuildInputs = [ makeWrapper ];
  dontBuild = true;
  installPhase = ''
    install -Dm644 speech.py "$out/lib/qwen-speech.py"
    makeWrapper ${python3}/bin/python3 "$out/bin/qwen-speech" \
      --add-flags "$out/lib/qwen-speech.py" \
      --set-default LOCAL_MODEL_ENDPOINT ${(import ../../lib/local-model.nix).endpoint} \
      --prefix PATH : ${
        lib.makeBinPath [
          openssh
          pipewire
        ]
      }
    makeWrapper "$out/bin/qwen-speech" "$out/bin/speak" --add-flags speak
  '';
  meta = {
    description = "Read text aloud through Gufo's speech route";
    license = lib.licenses.mit;
    platforms = lib.platforms.linux;
  };
}
