{
  inputs,
  pkgs,
  ...
}:
# What the Strix takes from nix-strix-halo. Gufo serves every model
# (modules/gufo.nix), and its package links its own XRT for the NPU.
let
  strixAi = inputs.nix-strix-halo.packages.${pkgs.stdenv.hostPlatform.system};
in
{
  environment.systemPackages = [
    strixAi.amdtop # CPU, GPU and NPU telemetry
    # `measure` and `gen` propose pool values (docs/gufo-demand.md).
    inputs.self.packages.${pkgs.stdenv.hostPlatform.system}.multi-gufo
  ];

  # Only the focused 0x80 MES blobs of upstream's `tuning` module. The whole
  # module would lower our 128 GiB GTT ceiling to its 80 GiB default.
  hardware.firmware = [ strixAi.strix-halo-mes-firmware ];
}
