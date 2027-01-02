{
  pkgs,
  self,
  lib,
  inputs,
  system,
}:
{
  fleet-connectivity =
    let
      strix = self.nixosConfigurations.strix-coordinator.config;
      nas = self.nixosConfigurations.nas.config;
      client = self.nixosConfigurations.client.config;
      clientPkgs = self.nixosConfigurations.client.pkgs;
      registry = import ../modules/mesh-registry.nix;
      localModel = import ../lib/local-model.nix;
      activeHosts = builtins.filter nas.myFleet.active (builtins.attrNames registry);

      heldKernel = inputs.nixpkgs-kernel.legacyPackages.${system}.linuxPackages_7_4.kernel;
      kernelOf = name: self.nixosConfigurations.${name}.config.boot.kernelPackages.kernel;
      pcHosts = builtins.filter (name: self.nixosConfigurations.${name}.config.boot.kernel.enable) (
        builtins.attrNames self.nixosConfigurations
      );
      journalPort = toString nas.services.journald.remote.port;
    in
    # Every configured host has a mesh row, and the reverse.
    assert builtins.attrNames self.nixosConfigurations == builtins.attrNames registry;
    # The NAS reaches each host in service only through its pinned key.
    assert builtins.all (
      name:
      let
        ssh = nas.home-manager.users.tom.programs.ssh.settings.${name}.data;
        pin = nas.programs.ssh.knownHosts.${name};
      in
      ssh.HostName == name
      && ssh.IdentitiesOnly
      && ssh.IdentityAgent == "none"
      && !ssh.ForwardAgent
      && ssh.StrictHostKeyChecking == "yes"
      && builtins.elem name pin.hostNames
      && pin.publicKey == registry.${name}.hostKey
      && pin.publicKey != ""
    ) activeHosts;

    # One held kernel derivation on every PC host. Only a host without a NixOS
    # kernel is exempt.
    assert lib.hasPrefix "7.4" heldKernel.version;
    assert lib.subtractLists pcHosts (builtins.attrNames self.nixosConfigurations) == [ "ps4-dummy" ];
    assert builtins.all (name: (kernelOf name).drvPath == heldKernel.drvPath) pcHosts;

    # Clients and the Strix agree on the model endpoint and its default model.
    assert localModel.endpoint == "http://strix-coordinator:${toString strix.services.gufo.port}";
    assert nas.services.utilityModel.endpoint == localModel.endpoint;
    assert strix.services.utilityModel.endpoint == localModel.endpoint;
    # The default must be a model the Strix really serves.
    assert builtins.elem localModel.modelId strix.services.gufo.roster;
    # Model bytes move only when a person asks: no unit or timer borrows them.
    assert
      !builtins.any (lib.hasPrefix "local-models") (
        builtins.attrNames strix.systemd.services ++ builtins.attrNames strix.systemd.timers
      );

    # The Strix sends its journal to the port where the NAS listens and admits it.
    assert nas.services.journald.remote.enable;
    assert
      strix.services.journald.upload.settings.Upload.URL
      == "http://${registry.nas.address}:${journalPort}";
    assert lib.hasInfix "ip saddr ${registry.strix-coordinator.address} tcp dport ${journalPort} accept"
      nas.networking.firewall.extraInputRules;

    assert strix.microvm.host.enable;
    # A hang during shutdown must still be reset by the hardware watchdog.
    assert lib.elem "watchdog.stop_on_reboot=0" strix.boot.kernelParams;

    # The NPU driver's firmware must win over the copy in linux-firmware, and
    # the npu shell must load the driver the client installs.
    assert
      let
        priorityOf =
          name:
          (lib.findFirst (
            output: lib.hasPrefix name (builtins.head output.paths).name
          ) (throw "no ${name} in the client's hardware.firmware") client.hardware.firmware.chosenOutputs)
          .priority;
      in
      priorityOf "linux-firmware-intel-vpu" < priorityOf clientPkgs.intel-npu-driver.name;
    assert lib.hasInfix "${builtins.unsafeDiscardStringContext clientPkgs.intel-npu-driver.outPath}/lib"
      self.devShells.${system}.npu.shellHook;
    pkgs.runCommand "fleet-connectivity" { } ''touch "$out"'';
}
