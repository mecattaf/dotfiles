{
  callPackage,
  llm-agents,
}:
# The dsh plugins selected for the hand-run profiles hy, mnemon and native
# (pkgs/dsh, T-31/#676). Each is a plain package directory with a `dsh.bundle`
# manifest; the dsh wrapper links them into $DSH_HOME/profiles/<name>/node_modules
# and lists them in that profile's bundles. None is ever mounted in the stock headless profile.
# checks.dsh-plugins and checks.dsh-mnemon boot the profiles.
let
  dshModules = "${llm-agents.dsh}/lib/node_modules/@deepseek-ai/dsh/node_modules";
  npmBundle = callPackage ./npm-bundle.nix { inherit dshModules; };
in
{
  # Owned native terminal catalogue, no input or process-allocation authority.
  kitty-native = callPackage ../agency-kitty/source/integration/dsh { };
  # PerryLink/jevcore's dsh plugin, offline (mock provider, no SDK). Selected
  # by no profile since the hand-run `herdr` profile left with Herdr v1;
  # checks.dsh-plugins still pins its build.
  jevcore = callPackage ./jevcore { };
  # Owned here: prints the plugins' ctx.logger lines (jevcore's ready line,
  # warnings) to stderr, which dsh itself never does.
  stderr-log = callPackage ./stderr-log { };
  # Mnemon's published JS plus its pinned runtime dependency closure.
  mnemon = callPackage ./mnemon { inherit npmBundle; };
  # The terminal chat that `dsh hy` opens.
  tui = callPackage ./tui { inherit npmBundle; };
}
