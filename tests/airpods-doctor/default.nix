# airpods-doctor, the exact script the client installs, against fake tools:
# canned BlueZ, PipeWire and pods answers, and a pw-record that writes a tone.
{ pkgs }:
let
  fakes = pkgs.runCommand "airpods-doctor-fakes" { } ''
    mkdir -p $out/bin
    cp ${./fakes}/* $out/bin/
    chmod +x $out/bin/*
    patchShebangs $out/bin
  '';
  doctor = pkgs.callPackage ../../pkgs/airpods-doctor {
    pipewire = fakes;
    pods = fakes;
    systemd = fakes;
    wireplumber = fakes;
  };
in
pkgs.runCommand "airpods-doctor-test" { nativeBuildInputs = [ doctor ]; } ''
  bash ${./test.sh} ${./fixtures}
  touch "$out"
''
