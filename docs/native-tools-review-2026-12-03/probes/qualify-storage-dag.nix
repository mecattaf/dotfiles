let
  f = builtins.getFlake "path:/tmp/dotfiles-native-storage-artifact-20261203";
  lib = f.inputs.nixpkgs.lib;
  dag = import (f.inputs.home-manager.outPath + "/modules/lib/dag.nix") { inherit lib; };
  activation = f.nixosConfigurations.nas.config.home-manager.users.tom.home.activation;
  graph = builtins.mapAttrs (_: v: { inherit (v) before after; data = ""; }) activation;
  beforeGraph = graph // { utilityStorage = graph.utilityStorage // { before = []; }; };
  sorted = g: map (v: v.name) (dag.topoSort g).result;
  before = sorted beforeGraph;
  after = sorted graph;
  index = name: names: lib.lists.findFirstIndex (x: x == name) null names;
in
assert index "reloadSystemd" before < index "utilityStorage" before;
assert index "writeBoundary" after < index "utilityStorage" after;
assert index "utilityStorage" after < index "reloadSystemd" after;
{
  inherit before after;
  edges = graph.utilityStorage;
  homeManager = f.inputs.home-manager.rev;
  passed = true;
}
