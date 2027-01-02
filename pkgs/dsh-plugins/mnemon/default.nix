{ lib, npmBundle }:
# Upstream names each dsh prerelease it accepts. dsh skips the plugin with a
# warning when its own is not named, and the build does not fail for it: that
# would hold back Claude Code and Codex with dsh. checks.dsh-mnemon tells.
npmBundle {
  pname = "dsh-mnemon";
  version = "1.0.13";
  lockFile = ./package-lock.json;
  # The independent Source/Strategy packages too.
  imports = [
    "lib/index.js"
    "node_modules/dsh-mnemon-source-documents/lib/index.js"
    "node_modules/dsh-mnemon-provider-mnemon-native/lib/index.js"
  ];
  meta = {
    description = "Composable local memory for the dedicated DSH Mnemon profile";
    homepage = "https://github.com/omdsh-dev/dsh-mnemon";
    license = lib.licenses.mit;
  };
}
