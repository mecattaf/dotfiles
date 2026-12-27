{
  writeShellApplication,
  writeText,
  python3,
  iputils,
  iproute2,
  openssh,
}:
let
  lan = import ../../lib/lan.nix;
  cfg = writeText "ps4-lan.json" (
    builtins.toJSON {
      inherit (lan) nas subnet ps4Linux;
      inherit (import ../../lib/ps4-netroot.nix) rootPath;
    }
  );
in
writeShellApplication {
  name = "ps4-remote";
  runtimeInputs = [
    python3
    iproute2
    iputils
    openssh
  ];
  text = ''
    exec python3 -IB ${./remote.py} ${cfg} "$@"
  '';
}
