{
  lib,
  writeShellApplication,
  coreutils,
  xauth,
  xinit,
  util-linux,
  chiaki-ng,
  tigervnc,
  bubblewrap,
  ps4-remote,
}:
let
  display = writeShellApplication {
    name = "ps4-display";
    runtimeInputs = [
      coreutils
      xauth
      xinit
      util-linux
      bubblewrap
    ];
    runtimeEnv = {
      CHIAKI = lib.getExe chiaki-ng;
      XVNC = lib.getExe' tigervnc "Xvnc";
    };
    text = builtins.readFile ./display.sh;
  };
in
writeShellApplication {
  name = "ps4-chiaki";
  runtimeInputs = [ ps4-remote ];
  text = ''
    case "''${1:-}" in
      register) test "$#" -eq 1 ;;
      stream) test "$#" -eq 2 && [[ -n "$2" && "$2" != -* ]] || exit 2 ;;
      *) echo 'Usage: ps4-chiaki register | stream NICKNAME' >&2; exit 2 ;;
    esac
    address=$(ps4-remote sony)
    echo "Verified Sony endpoint $address" >&2
    if [[ "$1" == register ]]; then
      set --
    else
      set -- --exit-app-on-stream-exit stream "$2" "$address"
    fi
    exec "$HOME/.local/bin/runtime-test" -- ${lib.getExe display} "$@"
  '';
}
