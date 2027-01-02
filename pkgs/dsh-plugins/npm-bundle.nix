{
  lib,
  stdenvNoCC,
  fetchurl,
  nodejs,
  dshModules,
}:
# A published dsh plugin plus its runtime dependencies, as a DSH bundle
# directory. Every registry tarball is fixed by package-lock's integrity hash.
# No npm/pnpm, install scripts or network access during activation.
{
  pname,
  # The package's name on npm, and the directory of its package-lock.json.
  npmName ? pname,
  version,
  lockFile,
  # Modules that must import, relative to the bundle.
  imports,
  meta,
}:
let
  lock = builtins.fromJSON (builtins.readFile lockFile);
  here = wanted: values: values == null || builtins.elem wanted values;
  # Prebuilt binaries for other systems stay out, and so do modules that the
  # plugin's own tarball already carries.
  packages = lib.filterAttrs (
    path: p:
    path != ""
    && !(p.inBundle or false)
    && here "linux" (p.os or null)
    && here "x64" (p.cpu or null)
    && here "glibc" (p.libc or null)
  ) lock.packages;
  unpack = path: package: ''
    mkdir -p "$out/${path}"
    tar -xzf ${
      fetchurl {
        url = package.resolved;
        hash = package.integrity;
      }
    } \
      -C "$out/${path}" --strip-components=1
  '';
in
stdenvNoCC.mkDerivation {
  inherit pname version meta;
  dontUnpack = true;
  nativeBuildInputs = [ nodejs ];
  installPhase = ''
    runHook preInstall
    ${lib.concatStringsSep "\n" (lib.mapAttrsToList unpack packages)}
    # Root output is a DSH bundle directory, as with the other fleet plugins.
    cp -r "$out/node_modules/${npmName}/". "$out/"
    rm -rf "$out/node_modules/${npmName}"
    ln -s "$out" "$out/node_modules/${npmName}"
    # Share DSH's exact peer instances (especially Cordis); no second runtime
    # or peer package version may be installed alongside the harness.
    for peer in ${dshModules}/*; do
      name="$(basename "$peer")"
      case "$name" in
        @*)
          mkdir -p "$out/node_modules/$name"
          for scoped in "$peer"/*; do
            target="$out/node_modules/$name/$(basename "$scoped")"
            if [ ! -e "$target" ]; then ln -s "$scoped" "$target"; fi
          done
          ;;
        *)
          if [ ! -e "$out/node_modules/$name" ]; then
            ln -s "$peer" "$out/node_modules/$name"
          fi
          ;;
      esac
    done
    runHook postInstall
  '';
  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    export HOME="$TMPDIR"
    node --input-type=module -e '
      const { createRequire } = await import("node:module");
      const [root, version, ...modules] = process.argv.slice(1);
      const m = createRequire(root + "/package.json")("./package.json");
      if (m.version !== version) throw new Error("unexpected version " + m.version);
      for (const module of modules) await import(root + "/" + module);
      process.exit(0);
    ' "$out" ${version} ${lib.escapeShellArgs imports}
    runHook postInstallCheck
  '';
}
