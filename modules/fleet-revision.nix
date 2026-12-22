{ inputs, lib, ... }:
let
  self = inputs.self;
  fleetRevision = {
    rev = self.rev or self.dirtyRev or "unknown";
    dirty = !(self ? rev);
    lastModified = self.lastModified or 0;
  };
in
{
  system.configurationRevision = lib.mkDefault fleetRevision.rev;
  system.systemBuilderCommands = ''
    printf '%s\n' ${lib.escapeShellArg (builtins.toJSON fleetRevision)} > "$out/fleet-revision.json"
  '';
}
