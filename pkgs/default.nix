{
  self,
  inputs,
  system,
  pkgs,
  overlays,
}:
let
  clientPkgs = self.nixosConfigurations.client.pkgs;
  amdAi = inputs.nix-amd-ai.packages.${system};
  strixAi = inputs.nix-strix-halo.packages.${system};
  gufo = inputs.gufo.packages.${system}.release;
  gufoPkgs = inputs.gufo.inputs.nixpkgs.legacyPackages.${system};
  gufoWithExtension =
    args:
    gufoPkgs.callPackage ./gufo-with-extension.nix (
      {
        gufoSource = inputs.gufo;
        inherit gufo;
      }
      // args
    );
  # Two extensions build a tokenizer with cargo: Gufo's own Rust toolchain, and
  # the crates their lock file names, offline.
  gufoRust = (gufoPkgs.extend inputs.gufo.inputs.rust-overlay.overlays.default).rust-bin.fromRustupToolchainFile "${inputs.gufo}/rust-toolchain.toml";
  withVendoredCrates =
    lockFile: old:
    let
      config = gufoPkgs.writeText "cargo-config.toml" ''
        [source.crates-io]
        replace-with = "vendored-sources"
        [source.vendored-sources]
        directory = "${gufoPkgs.rustPlatform.importCargoLock { inherit lockFile; }}"
        [net]
        offline = true
      '';
    in
    {
      buildCommand = ''
        export CARGO_HOME=$TMPDIR/cargo-home
        install -Dm644 ${config} $CARGO_HOME/config.toml
      ''
      + old.buildCommand;
    };
  ps4Platform = pkgs.callPackage ./ps4-platform { };
  ps4AeoliaPhy = pkgs.callPackage ./ps4-platform/aeolia-phy.nix { };
  ps4Image = self.nixosConfigurations.ps4-dummy.extendModules {
    modules = [
      (import ./ps4-installer/image.nix { })
    ];
  };
in
{
  domicile-test = pkgs.buildEnv {
    name = "domicile-test";
    paths = [
      self.nixosConfigurations.client.config.programs.domicile.package
      pkgs.kitty
      pkgs.wl-clipboard
      pkgs.dbus
    ];
    pathsToLink = [
      "/bin"
      "/libexec/domicile/shells"
    ];
  };

  inherit (pkgs)
    qwen-speech
    speech-session
    paper-render
    utility-model
    dsh
    fontbuilder
    land
    local-models-prune
    mactahoe-gtk-theme
    mactahoe-claude-gtk-theme
    mactahoe-icon-theme
    sfmono-liga
    ;

  # Take the NAS's own builds, so these match what it installs.
  inherit (self.nixosConfigurations.nas.pkgs)
    brother-print-text
    fleet-status
    mnemon
    paper-daemon
    scheduled
    ;

  npu-check = clientPkgs.callPackage ./npu-check { };
  podpower = clientPkgs.callPackage ./podpower { };
  pods = clientPkgs.callPackage ./pods { };
  voxtype-openvino = clientPkgs.callPackage ./voxtype-openvino { };
  airpods-doctor = clientPkgs.callPackage ./airpods-doctor {
    inherit (self.packages.${system}) pods;
  };

  stable-diffusion-cpp-rocm = amdAi.stable-diffusion-cpp-rocm;
  inherit (strixAi)
    ec-su-axb35-monitor
    llama-cpp-rocm
    llama-cpp-vulkan
    strix-halo-mes-firmware
    ;

  inherit gufo;
  inherit (self.nixosConfigurations.strix-coordinator.pkgs) call-diarize;
  # The older comparison, with the Python reference and its PyTorch.
  call-diarize-reference = pkgs.call-diarize;

  gufo-call-diarization =
    let
      extension = inputs.call-diarization-gufo-extension;
      nemo-speech-cpp = gufoPkgs.callPackage "${extension}/nix/nemo-speech-cpp.nix" { };
    in
    gufoWithExtension {
      inherit extension;
      moduleAttrs = {
        CMAKE_PREFIX_PATH = "${nemo-speech-cpp}";
      };
      passthru = { inherit nemo-speech-cpp; };
    };
  gufo-vibevoice-asr =
    let
      extension = inputs.vibevoice-asr-gufo-extension;
      aotriton = gufoPkgs.callPackage "${extension}/nix/aotriton-source.nix" {
        hipRuntime = gufo.rocmPackages.clr;
        deviceLibs = gufo.rocmPackages.rocm-device-libs;
      };
    in
    gufoWithExtension {
      inherit extension;
      moduleAttrs = old: {
        PKG_CONFIG_LIBDIR = "${aotriton}/lib/pkgconfig";
        nativeBuildInputs = (old.nativeBuildInputs or [ ]) ++ [ gufoPkgs.pkg-config ];
      };
      passthru = { inherit aotriton; };
    };
  gufo-qwen3-embedding-8b = gufoWithExtension {
    extension = inputs.qwen3-embedding-8b-gufo-extension;
  };
  gufo-hy4flash = gufoWithExtension { extension = inputs.hy4-gufo-extension; };
  gufo-muse-glimmer = gufoWithExtension { extension = inputs.muse-glimmer-gufo-extension; };
  gufo-qwen3-guard = gufoWithExtension { extension = inputs.qwen3-guard-gufo-extension; };
  gufo-privacy-filter =
    let
      extension = inputs.privacy-filter-gufo-extension;
    in
    gufoWithExtension {
      inherit extension;
      moduleAttrs =
        old:
        withVendoredCrates "${extension}/src/privacy_filter/tokenizer-rs/Cargo.lock" old
        // {
          nativeBuildInputs = (old.nativeBuildInputs or [ ]) ++ [ gufoRust ];
        };
    };
  gufo-granite =
    let
      extension = inputs.granite-gufo-extension;
      aotriton = gufoPkgs.callPackage "${extension}/nix/aotriton-source.nix" {
        hipRuntime = gufo.rocmPackages.clr;
        deviceLibs = gufo.rocmPackages.rocm-device-libs;
      };
      miopen = gufoPkgs.callPackage "${extension}/nix/miopen-source.nix" {
        inherit (gufo.rocmPackages) miopen;
      };
      # The extension finds its Rust toolchain through pkg-config.
      rust = gufoPkgs.writeTextDir "lib/pkgconfig/granite-rust-toolchain.pc" ''
        prefix=${gufoRust}
        Name: granite-rust-toolchain
        Description: Gufo's Rust toolchain
        Version: ${gufoRust.version}
      '';
    in
    gufoWithExtension {
      inherit extension;
      moduleAttrs =
        old:
        withVendoredCrates "${extension}/src/granite/tokenizer-rs/Cargo.lock" old
        // {
          PKG_CONFIG_LIBDIR = gufoPkgs.lib.makeSearchPath "lib/pkgconfig" [
            aotriton
            miopen
            rust
          ];
          nativeBuildInputs = (old.nativeBuildInputs or [ ]) ++ [ gufoPkgs.pkg-config ];
        };
      passthru = { inherit aotriton miopen; };
    };
  multi-gufo = import inputs.multi-gufo { inherit pkgs; };
  live-iso = strixAi.live-iso;
  nas-installer-iso =
    (import ../hosts/nas/installer.nix {
      inherit (inputs) nixpkgs;
      inherit system overlays;
    }).config.system.build.isoImage;

  ps4-mesa = self.nixosConfigurations.ps4-dummy.config.hardware.graphics.package;
  ps4-kernel = ps4Platform.kernel;
  ps4-universal-kernel = ps4Platform.universalKernel;

  ps4-universal-aeolia-phy-kernel = ps4AeoliaPhy.kernel;
  ps4-aeolia-phy-compile-check = ps4AeoliaPhy.compileCheck;
  ps4-universal-aeolia-phy-boot-files = ps4Platform.universalAeoliaPhyBootFiles;
  ps4-universal-boot-files = ps4Platform.universalBootFiles;
  ps4-reference-kernel = ps4Platform.referenceKernel;
  ps4-loader = ps4Platform.loader;
  ps4-loader-diagnostic = ps4Platform.diagnosticLoader;
  ps4-initramfs = ps4Platform.initramfs;
  ps4-boot-files = self.nixosConfigurations.ps4-dummy.config.system.build.ps4BootFiles;
  ps4-installer = pkgs.callPackage ./ps4-installer { };
  ps4-host-check = pkgs.callPackage ./ps4-host-check { };
  ps4-memory-probe = pkgs.callPackage ./ps4-memory-probe { };
  ps4-dummy-usb-image = ps4Image.config.system.build.sdImage;
  ps4-dummy-universal-usb-image =
    (ps4Image.extendModules {
      modules = [ { myPs4.kernelVariant = "universal"; } ];
    }).config.system.build.sdImage;
  ps4-dummy-aeolia-phy-usb-image =
    (ps4Image.extendModules {
      modules = [ { myPs4.kernelVariant = "universal-aeolia-phy"; } ];
    }).config.system.build.sdImage;
  ps4-dummy-fleet-usb-image =
    (ps4Image.extendModules {
      modules = [ { myPs4.fleetSuite.enable = true; } ];
    }).config.system.build.sdImage;

  strix-worker-disko-offline =
    (self.nixosConfigurations.strix-worker.extendModules {
      modules = [ { disko.rootMountPoint = "/mnt/strix-worker-install"; } ];
    }).config.system.build.diskoScript;
}
