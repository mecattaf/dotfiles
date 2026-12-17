# The unmodified Gufo package, loading one published extension as a module.
#
# Gufo builds the module itself, with its own Nix module store (docs/extensions.md,
# "Pinning modules with Nix"). gufo.lib.withExtensionModules is the same thing
# in one call, but it takes no native libraries for the module build and its
# result has no extensionMetadata, which mkGufoServe needs to accept the
# extension's provider and options. Those are the two gaps this file closes.
#
# Use Gufo's pinned package set for the SDK and native dependencies.
{
  lib,
  callPackage,
  runCommand,
  writeText,
  makeWrapper,
  jq,
  binutils-unwrapped,
  removeReferencesTo,
  gufoSource,
  gufo,
  # Pinned extension source: a `flake = false` input.
  extension,
  # Extra attributes of the module build, given its old ones: where CMake or
  # pkg-config finds the extension's native libraries.
  moduleAttrs ? _: { },
  passthru ? { },
}:
let
  nix = "${gufoSource}/.devops/nix";
  manifest = builtins.fromJSON (builtins.readFile "${extension}/extension.json");
  store = (callPackage "${nix}/extension-modules.nix" { }).store {
    inherit gufo;
    extensions = [ extension ];
  };
  modules = (store.overrideAttrs moduleAttrs).overrideAttrs {
    # The SDK forces -g in RelWithDebInfo. Host strip cannot reach the
    # compressed HIP device debug data. Remap its SDK paths before LLVM
    # bundles the device code, without editing the compressed bytes.
    CMAKE_TOOLCHAIN_FILE = writeText "gufo-hip-debug-paths.cmake" ''
      add_compile_options("$<$<COMPILE_LANGUAGE:HIP>:-fdebug-prefix-map=${gufo.sdk}=/gufo-sdk>")
    '';
  };
in
runCommand
  "gufo-${lib.replaceStrings [ "_" ] [ "-" ] manifest.name}-${manifest.version}-${gufo.revision}"
  {
    nativeBuildInputs = [
      makeWrapper
      jq
      binutils-unwrapped
      removeReferencesTo
    ];
    # The built module refers to Gufo's SDK, and with it the whole compiler
    # toolchain, through its debug info and one search path to its own store
    # path. The host needs none of that.
    disallowedRequisites = [ gufo.sdk ];
    passthru = {
      inherit gufo modules extension;
      inherit (manifest) version;
      extensionMetadata = import "${nix}/extension-metadata.nix" {
        inherit lib;
        extensions = [ extension ];
      };
    }
    // passthru;
    meta = {
      description = "Gufo with the ${manifest.name} extension loaded as a module";
      platforms = [ "x86_64-linux" ];
      mainProgram = "gufo";
    };
  }
  ''
    mkdir -p $out/bin $out/lib/gufo
    cp -r --no-preserve=ownership ${modules} $out/lib/gufo/extensions
    chmod -R u+w $out/lib/gufo/extensions
    strip --strip-debug $out/lib/gufo/extensions/*/modules/*.so
    remove-references-to -t ${modules} $out/lib/gufo/extensions/*/modules/*.so
    makeWrapper ${gufo}/bin/gufo $out/bin/gufo \
      --set-default GUFO_EXTENSIONS_DIR $out/lib/gufo/extensions
    ln -s gufo $out/bin/gufo-server

    # Gufo skips a module it cannot load, so ask it. No GPU and no weights.
    export HOME=$TMPDIR
    $out/bin/gufo diagnose --section extensions --json > extensions.json
    jq -e --arg name ${lib.escapeShellArg manifest.name} \
      --argjson ids ${lib.escapeShellArg (builtins.toJSON (map (p: p.id) manifest.providers))} '
        ([.builtExtensions[] | select(.name == $name) | .source | startswith("module:")] == [true])
        and ($ids - [.providers[] | select(.available) | .id] == [])
      ' extensions.json || { cat extensions.json >&2; exit 1; }
  ''
