# The Imagine shell for Domicile, built the way upstream builds Manganese.
#
# `imagineTree` is a checkout of the Domicile repository that also carries
# shells/imagine and shells/imagine-kit (Tom's branch). Only the shell module
# and its two paired app modules are built from it. The compositor, the
# engine and the config builder stay the ones `inputs.domicile` selects, so the
# stock Manganese config and the rescue shell never run fork code.
#
# A prebuilt shell bundles its own copy of the SDK (docs/SHELL-PACKAGING.md:
# "A standalone build bundles its own copies"), and upstream has no version
# handshake between a shell and its host. So the bundle is only used when
# every host-defining path of the tree is byte-identical to the pinned
# upstream source: `mismatches` must be empty.
{
  pkgs,
  lib,
  domicileSource,
  imagineTree,
  bunPkgs,
}:
let
  tree = toString imagineTree;
  upstream = toString domicileSource;
  present = builtins.pathExists "${tree}/shells/imagine/build-native.sh";

  # What the host is made of, and what a bundle built from the tree speaks to.
  # The component library is left out on purpose: it is UI that ships inside
  # the bundle, and the fork changes it. Root package.json, bun.lock and
  # distro/nix/workspace.nix are left out too: they hold the tree's own
  # workspace members and the hashes derived from them.
  platformOf =
    root:
    builtins.path {
      name = "domicile-host-contract";
      path = "${root}/platform";
      filter = path: _type: !(lib.hasInfix "/platform/sdk/component-library" (toString path));
    };
  # Files, not directories: builtins.hashFile reads one file.
  contractFiles = [
    "Cargo.lock"
    "Cargo.toml"
    "flake.lock"
    "flake.nix"
    "distro/nix/bun.nix"
    "distro/nix/engine.nix"
    "distro/nix/binaries.nix"
    "distro/programs"
  ];
  sameFile =
    relative:
    let
      ours = "${tree}/${relative}";
      theirs = "${upstream}/${relative}";
    in
    builtins.pathExists ours
    && builtins.pathExists theirs
    && builtins.hashFile "sha256" ours == builtins.hashFile "sha256" theirs;
  mismatches =
    if !present then
      [ "shells/imagine (the tree carries no Imagine shell)" ]
    else
      lib.optional ("${platformOf tree}" != "${platformOf upstream}") "platform/ (outside sdk/component-library)"
      ++ builtins.filter (relative: !sameFile relative) contractFiles;

  # The tree's own workspace derivations: its node_modules fixed-output hash
  # and the configure phase upstream's package uses (distro/nix/package.nix).
  # A stale hash there fails only on a store that never built that path; a
  # first build should use --rebuild on the node_modules derivation.
  workspace = import "${tree}/distro/nix/workspace.nix" { pkgs = bunPkgs; };

  package =
    if !present then
      throw "programs.domicilePhysical.imagine: the tree carries no shells/imagine"
    else
      bunPkgs.stdenv.mkDerivation {
        pname = "imagine-shell";
        version = imagineTree.shortRev or "0";
        src = imagineTree;
        nativeBuildInputs = [
          bunPkgs.bun
          workspace.bunAsNode
          bunPkgs.jq
        ];
        configurePhase = workspace.configure;
        # build-native.sh is the tree's own native build: the shell module,
        # then Settings and History in their Imagine mode. It installs nothing.
        buildPhase = ''
          runHook preBuild
          patchShebangs distro shells/imagine
          shells/imagine/build-native.sh
          runHook postBuild
        '';
        # `shell/` is the directory `domicile` serves; `app-modules/` is what
        # DOMICILE_APP_MODULES names. Each stays one directory, as built.
        installPhase = ''
          runHook preInstall
          mkdir -p "$out"
          cp -a shells/imagine/.vite/renderer/main_window "$out/shell"
          cp -a shells/imagine/.vite/app-modules "$out/app-modules"
          for file in shell/shell.js shell/options.json \
            app-modules/settings/settings.js app-modules/settings/policies.json \
            app-modules/history/history.js app-modules/history/policies.json; do
            test -s "$out/$file" || { echo "imagine-shell: no $file" >&2; exit 1; }
          done
          runHook postInstall
        '';
        dontFixup = true;
        meta = {
          description = "Imagine, Tom's shell for Domicile, with its paired Settings and History";
          platforms = [ "x86_64-linux" ];
        };
      };
in
{
  inherit
    present
    mismatches
    package
    ;
}
