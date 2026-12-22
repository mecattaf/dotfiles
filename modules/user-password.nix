{
  config,
  lib,
  ...
}:
# With mutableUsers this seeds new accounts only. Preserve root recovery.
# Check agenix ordering again before switching to sysusers or userborn.
let
  ciphertext = ../secrets/tom-password-hash.age;
  havePasswordHash = builtins.pathExists ciphertext;
in
{
  config =
    lib.mkIf
      (
        config.mySecrets.enable
        && havePasswordHash
        && (config.myFleet.has "brain" || config.myFleet.has "seat")
      )
      {
        age.secrets.tom-password-hash = {
          file = ciphertext;
          owner = "root";
          group = "root";
          mode = "400";
        };

        users.users.tom.hashedPasswordFile = config.age.secrets.tom-password-hash.path;
      };
}
