{ inputs, ... }:
{
  imports = [ inputs.microvm.nixosModules.host ];
  microvm.host.enable = true;
}
