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
      inherit (self.lib) localModelCatalog rollingInputOverrides;
      strix = self.nixosConfigurations.strix-coordinator.config;
      strixWorker = self.nixosConfigurations.strix-worker.config;
      nas = self.nixosConfigurations.nas.config;

      client = self.nixosConfigurations.client.config;
      clientPkgs = self.nixosConfigurations.client.pkgs;
      heldKernel = inputs.nixpkgs-kernel.legacyPackages.${system}.linuxPackages_7_4.kernel;
      kernelOf = name: self.nixosConfigurations.${name}.config.boot.kernelPackages.kernel;
      pcHosts = builtins.filter (name: self.nixosConfigurations.${name}.config.boot.kernel.enable) (
        builtins.attrNames self.nixosConfigurations
      );
      meshRegistry = import ../modules/mesh-registry.nix;
      retiredWorker = "work" + "er";
      hostSets = [
        (builtins.attrNames self.nixosConfigurations)
        (builtins.attrNames meshRegistry)
      ];
      expectedHosts = [
        "client"
        "nas"
        "ps4-dummy"
        "strix-coordinator"
        "strix-worker"
      ];
      retiredAliases = lib.concatStringsSep "|" [
        (retiredWorker + "-tb")
        ("strix-" + "tb")
      ];
      removedModel = "qwo" + "pus";
    in

    assert lib.all (hosts: hosts == expectedHosts) hostSets;

    assert
      meshRegistry.strix-coordinator.aliases == [
        "strix-coordinator"
        "strix"
        "10.42.0.2"
      ];
    assert meshRegistry.client.hostKey != "";
    assert !(lib.hasInfix "QoQJxxP" meshRegistry.client.hostKey);
    assert meshRegistry.client.userKey == meshRegistry.strix-coordinator.userKey;
    assert
      meshRegistry.client.aliases == [
        "client"
        "10.42.0.16"
      ];
    assert strix.networking.hosts."10.42.0.16" == [ "client" ];

    assert
      client.networking.hosts."10.42.0.2" == [
        "strix-coordinator"
        "strix"
      ];

    assert client.networking.hosts."10.42.0.1" == [ "nas" ];
    assert client.networking.hosts."127.0.0.2" == [ "client" ];
    assert client.networking.hostName == "client";
    assert !client.services.journald.upload.enable;
    assert client.services.tailscale.enable;
    assert !(client.age.secrets ? tailscale-authkey);
    assert !(client.systemd.services ? tailscaled-autoconnect);
    assert !client.services.printing.enable;
    assert client.mySecrets.enable;
    assert client.services.zenbook-duo-daemon.enable;
    assert strix.networking.hosts."10.42.0.1" == [ "nas" ];
    assert builtins.elem "strix-coordinator" nas.networking.hosts."10.42.0.2";
    assert strix.networking.hosts."127.0.0.2" == [ ];

    assert
      strix.networking.hosts."10.42.0.2" == [
        "strix-coordinator"
        "strix"
      ];

    assert nas.networking.hosts."127.0.0.2" == [ "nas" ];
    assert nas.services.journald.remote.enable;
    assert strix.services.journald.upload.settings.Upload.URL == "http://10.42.0.1:19532";
    assert strix.services.journald.settings.Journal.Storage == "persistent";
    assert strix.services.journald.settings.Journal.SystemMaxUse == "4G";
    assert lib.hasInfix "ip saddr 10.42.0.2 tcp dport 19532 accept"
      nas.networking.firewall.extraInputRules;

    assert builtins.all
      (
        name:
        let
          ssh = nas.home-manager.users.tom.programs.ssh.settings.${name}.data;
          pin = nas.programs.ssh.knownHosts.${name};
        in
        ssh.HostName == name
        && ssh.AddressFamily == "inet"
        && ssh.IdentitiesOnly
        && ssh.IdentityAgent == "none"
        && !ssh.ForwardAgent
        && ssh.StrictHostKeyChecking == "yes"
        && builtins.elem name pin.hostNames
        && pin.publicKey == meshRegistry.${name}.hostKey
        && pin.publicKey != ""
      )
      [
        "client"
        "nas"
        "strix-coordinator"
      ];
    assert strix.services.tailscale.enable;
    assert
      strix.services.tailscale.extraUpFlags == [
        "--hostname=strix-coordinator"
        "--accept-dns=false"
        "--ssh=false"
        "--accept-routes=false"
        "--exit-node="
      ];
    assert strix.services.tailscale.extraSetFlags == strix.services.tailscale.extraUpFlags;
    assert !(strix.age.secrets ? tailscale-authkey);
    assert nas.services.tailscale.enable;
    assert lib.elem "--advertise-routes=10.42.0.0/24" nas.services.tailscale.extraUpFlags;
    assert !nas.programs.niri.enable;
    assert !nas.services.greetd.enable;
    assert !nas.services.pipewire.enable;
    assert nas.services.printing.enable;
    assert !nas.services.printing.browsed.enable;
    assert nas.services.avahi.enable;
    assert nas.services.avahi.settings.server.allow-interfaces == [ "enp1s0" ];
    assert
      (lib.sort builtins.lessThan nas.networking.firewall.interfaces.tailscale0.allowedTCPPorts) == [
        22
        53
        80
        2283
        4533
        8790
        32400
      ];
    assert builtins.hasAttr "home-manager" self.nixosConfigurations.nas.options;
    assert nas.myNas.storage.enable;
    assert nas.myNas.media.enable;
    assert nas.services.immich.enable;
    assert nas.services.navidrome.enable;
    assert strix.myNasClient.useRemoteStorage;
    assert !(strix.myNasClient ? relayMedia);
    assert strix.systemd.sockets ? immich-ml-access;

    assert !strix.nix.distributedBuilds;
    assert strix.nix.buildMachines == [ ];

    assert !(strix.systemd.services ? local-models-sync);
    assert !(strix.systemd.services ? local-models-borrow);

    assert !(strix.systemd.timers ? local-models-sync);
    assert !(strix.systemd.timers ? local-models-borrow);

    assert
      builtins.length (
        lib.filter (package: lib.getName package == "local-models-borrow") strix.environment.systemPackages
      ) == 1;

    assert (nas.systemd.services.library-fetch.wantedBy or [ ]) == [ ];
    assert !(self.nixosConfigurations.strix-coordinator.options ? myCluster);

    assert
      lib.sort builtins.lessThan strix.services.local-models.artifacts == lib.sort builtins.lessThan [
        "d3-ultra-bf16"
        "hy-memory-30b-a3b-bf16"
        "nemotron-3.5-transcribe-iq4-nl-reference"
        "qwen38-flash-next-gguf"
        "qwen3-asr-1.7b"
        "qwen3-tts-12hz-1.7b-base"
        "qwen-image-2.1"
        "vibevoice-asr-dflash2-bf16-reference"
        "vibevoice-asr-hf-reference"
        "vibevoice-asr-streaming-7b-bf16"
        "qwen3-tts-1.7b-base-q8-0"
        "qwen-k2so-midway-b"
        "qwen3-tts-tokenizer-f32"
        "qwen3-embedding-8b-q8-gguf"
      ];
    assert
      lib.sort builtins.lessThan strixWorker.services.local-models.artifacts == lib.sort builtins.lessThan
        (
          lib.subtractLists [
            "d3-ultra-bf16"
            "hy-memory-30b-a3b-bf16"
            "nemotron-3.5-transcribe-iq4-nl-reference"
            "vibevoice-asr-dflash2-bf16-reference"
            "vibevoice-asr-hf-reference"
            "qwen3-embedding-8b-q8-gguf"
          ] strix.services.local-models.artifacts
        );
    assert builtins.attrNames localModelCatalog == [ "artifacts" ];
    assert
      builtins.attrNames localModelCatalog.artifacts == [
        "d3-ultra-bf16"
        "hy-memory-30b-a3b-bf16"
        "minimax-h3-fl2va"
        "nemotron-3.5-transcribe-iq4-nl-reference"
        "qwen-image-2.1"
        "qwen-k2so-midway-b"
        "qwen3-asr-1.7b"
        "qwen3-embedding-8b-q8-gguf"
        "qwen3-tts-1.7b-base-q8-0"
        "qwen3-tts-12hz-1.7b-base"
        "qwen3-tts-tokenizer-f32"
        "qwen38-flash-next-gguf"
        "vibevoice-asr-dflash2-bf16-reference"
        "vibevoice-asr-hf-reference"
        "vibevoice-asr-streaming-7b-bf16"
      ];
    assert builtins.all (id: localModelCatalog.artifacts.${id}.source.gate == null) (
      builtins.attrNames localModelCatalog.artifacts
    );
    assert strix.services.gufo.enable;
    assert strix.services.gufo.llm.servedModelName == (import ../lib/local-model.nix).modelId;
    assert
      builtins.sort builtins.lessThan (
        pkgs.lib.unique (
          map (n: strix.services.gufo.alternates.${n}.servedModelName) (
            builtins.attrNames strix.services.gufo.alternates
          )
        )
      ) == builtins.sort builtins.lessThan (import ../lib/local-model.nix).alternates;
    assert strix.services.utilityModel.endpoint == (import ../lib/local-model.nix).endpoint;
    assert
      (import ../lib/local-model.nix).endpoint
      == "http://strix-coordinator:${toString strix.services.gufo.port}";

    assert strix.services.utilityModel.enable;
    assert strix.services.utilityModel.modelId == "qwen3.8-flash-next";
    assert !(strix.virtualisation.oci-containers.containers ? halogen);
    assert !(strix.systemd.services ? podman-halogen);
    assert lib.elem "amdgpu.gttsize=126976" strix.boot.kernelParams;
    assert
      builtins.length (
        lib.filter (package: lib.getName package == "utility-model") strix.environment.systemPackages
      ) == 1;

    assert strix.services.llama-swap.enable;
    assert strix.services.llama-swap.port == strix.services.gufo.port;
    assert strix.systemd.services.gufo-llm.wantedBy == [ ];
    assert !(strix.systemd.targets ? flashnext-lane);

    assert !strix.services.adguardhome.enable;
    assert strix.microvm.host.enable;
    assert strix.microvm.stateDir == "/var/lib/microvms";
    assert strix.fileSystems.${strix.microvm.stateDir}.device == "/persist/var/lib/microvms";
    assert builtins.elem "bind" strix.fileSystems.${strix.microvm.stateDir}.options;
    assert strix.systemd.services."failure-notify@".serviceConfig.Type == "oneshot";
    assert strix.systemd.timers ? tripwire-coredump;
    assert strix.systemd.timers ? tripwire-user-unit-failure;
    assert strix.systemd.timers ? failure-marker-reconcile;
    assert !strix.hardware.amd-npu.enable;
    assert !strix.hardware.amd-npu.enableNPU;
    assert !strixWorker.hardware.amd-npu.enable;
    assert strix.myStrixCompute.npu.enable;
    assert lib.elem "iommu=pt" strix.boot.kernelParams;
    assert !(lib.elem "amd_iommu=off" strix.boot.kernelParams);
    assert !(lib.elem "amd_iommu=on" strix.boot.kernelParams);
    assert !(lib.elem "amdxdna" strix.boot.blacklistedKernelModules);
    assert builtins.elem "render" strix.systemd.services.llama-swap.serviceConfig.SupplementaryGroups;
    assert strix.systemd.services.llama-swap.serviceConfig.LimitMEMLOCK == "infinity";
    assert !(strix.systemd.services.llama-swap.serviceConfig.PrivateDevices or false);
    assert !(strix.systemd.services.llama-swap.serviceConfig ? DevicePolicy);
    assert !(strix.systemd.services.llama-swap.serviceConfig ? DeviceAllow);
    assert !strixWorker.myStrixCompute.npu.enable;
    assert lib.elem "amd_iommu=off" strixWorker.boot.kernelParams;
    assert !(lib.elem "iommu=pt" strixWorker.boot.kernelParams);
    assert lib.elem "amdxdna" strixWorker.boot.blacklistedKernelModules;
    assert client.hardware.cpu.intel.npu.enable;
    assert builtins.elem clientPkgs.intel-npu-driver client.hardware.graphics.extraPackages;
    assert builtins.elem clientPkgs.intel-compute-runtime client.hardware.graphics.extraPackages;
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
    assert !strix.hardware.cpu.intel.npu.enable;
    assert !strixWorker.hardware.cpu.intel.npu.enable;
    assert !nas.hardware.cpu.intel.npu.enable;

    assert lib.elem "watchdog.stop_on_reboot=0" strix.boot.kernelParams;

    assert
      pcHosts == [
        "client"
        "nas"
        "strix-coordinator"
        "strix-worker"
      ];
    assert
      builtins.filter (name: !self.nixosConfigurations.${name}.config.boot.kernel.enable) (
        builtins.attrNames self.nixosConfigurations
      ) == [ "ps4-dummy" ];
    assert heldKernel.version == "7.4";
    assert builtins.all (name: (kernelOf name).drvPath == heldKernel.drvPath) pcHosts;
    assert !(builtins.any (override: override.name == "nixpkgs-kernel") rollingInputOverrides);
    assert !(strix.environment.etc ? "local-models/fastflowlm.json");

    assert lib.all (unit: !(lib.hasPrefix "flm-" unit)) (builtins.attrNames strix.systemd.services);
    pkgs.runCommand "fleet-connectivity" { } ''
      if ${pkgs.ripgrep}/bin/rg --line-number '${retiredAliases}' ${self}; then
        echo "retired mesh alias found" >&2
        exit 1
      fi
      if ${pkgs.ripgrep}/bin/rg --ignore-case --line-number '${removedModel}' ${self}; then
        echo "removed local-model identity found" >&2
        exit 1
      fi
      touch "$out"
    '';
}
