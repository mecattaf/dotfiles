{
  pkgs,
  self,
  lib,
}:
let
  hosts = self.nixosConfigurations;
  # Disabled by default on every host, and absent from every proxy.
  offEverywhere = lib.all (
    name:
    let
      c = hosts.${name}.config;
    in
    !(c.services.reax-decision.enable or false)
    && !(c.services.llama-swap.settings.models or { } ? reax14)
  ) (builtins.attrNames hosts);
  base = hosts.strix-coordinator;
  on = base.extendModules { modules = [ { services.reax-decision.enable = true; } ]; };
  ton = on.config.services.llama-swap.settings.models.reax14;
  custom =
    (base.extendModules {
      modules = [
        {
          services.reax-decision = {
            enable = true;
            idleSeconds = 90;
            modelRoot = "/srv/reax";
          };
        }
      ];
    }).config.services.llama-swap.settings.models.reax14;
  # The launcher text is shellchecked against a stub engine, so the check never
  # builds Gufo itself.
  stub =
    (base.extendModules {
      modules = [
        {
          services.reax-decision = {
            enable = true;
            package = pkgs.writeShellScriptBin "gufo" "exit 0";
          };
        }
      ];
    }).config.services.llama-swap.settings.models.reax14;
  cmd = on.config.services.reax-decision.command;
  launcher = lib.head (lib.splitString " " stub.cmd);
  unitText = builtins.toJSON {
    inherit (on.config.systemd.services.llama-swap) environment conflicts after;
    serviceConfig = removeAttrs on.config.systemd.services.llama-swap.serviceConfig [ "ExecStart" ];
  };
  baseUnitText = builtins.toJSON {
    inherit (base.config.systemd.services.llama-swap) environment conflicts after;
    serviceConfig = removeAttrs base.config.systemd.services.llama-swap.serviceConfig [ "ExecStart" ];
  };
in
assert offEverywhere;
assert !(base.config.services.llama-swap.settings.models ? reax14);
assert ton.ttl == 600 && custom.ttl == 90;
assert ton.checkEndpoint == "/ready" && ton.useModelName == "reax14";
assert lib.hasInfix
  "serve --host 127.0.0.1 --port \"$REAX_DEMAND_PORT\" decision --model /var/lib/local-models/reax-1.4/reax14-native-reference.json --served-model-name reax14"
  cmd;
assert lib.hasSuffix " \${PORT}" ton.cmd;
# No power or platform-profile change in the route, the unit or the command.
assert
  !(lib.any (w: lib.hasInfix w (cmd + ton.cmd)) [
    "platform_profile"
    "power-profiles"
    "powerprofilesctl"
    "ryzenadj"
  ]);
# Enabling the route changes the llama-swap unit only through its config file.
assert unitText == baseUnitText;
pkgs.runCommand "reax-demand"
  {
    nativeBuildInputs = [ pkgs.shellcheck ];
  }
  ''
    shellcheck ${launcher}
    grep -q 'GUFO_EXTENSIONS_DIR=/var/lib/gufo-extensions' ${launcher}
    ! grep -Eq 'platform_profile|powerprofilesctl|ryzenadj' ${launcher}
    touch "$out"
  ''
