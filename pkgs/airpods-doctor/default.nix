{
  writeShellApplication,
  coreutils,
  gawk,
  gnugrep,
  gnused,
  jq,
  pipewire,
  pods,
  python3,
  systemd,
  wireplumber,
}:
# Read-only checks of the AirPods stack: one PASS or FAIL line per step. The
# tools are arguments so that tests/airpods-doctor can run this exact script
# against fakes.
writeShellApplication {
  name = "airpods-doctor";
  runtimeInputs = [
    coreutils
    gawk
    gnugrep
    gnused
    jq
    pipewire # pw-dump, pw-record
    pods
    python3
    systemd # busctl, systemctl
    wireplumber # wpctl
  ];
  text = builtins.readFile ./airpods-doctor.sh;
}
