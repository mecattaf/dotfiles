# Source-pinned Kitty leaf update; host nixpkgs/Mesa/kernel stay unchanged.
# Version-free file name: a release bump edits the literals below only.
{ pkgs, go ? pkgs.go_1_26, shaderSlang ? pkgs.shader-slang }:
let
  version = "0.51.1";
  src = pkgs.fetchFromGitHub {
    owner = "kovidgoyal";
    repo = "kitty";
    tag = "v${version}";
    hash = "sha256-ioQlffhcAJUI78Y+wMfd5q9Uwn19ZeAq8V0qpzo4glA=";
  };
  modules = (pkgs.buildGo126Module.override { inherit go; }) {
    pname = "kitty-go-modules";
    inherit version src;
    vendorHash = "sha256-fur8v4/MaorI7oPgzAUOD3TLIu2dNi3zZY60dL1gUoY=";
  };
in (pkgs.kitty.override { go_1_26 = go; }).overrideAttrs (old: {
  inherit version src;
  patches = old.patches ++ [ ./kitty-memory-procfs-fallback.patch ];
  goModules = modules.goModules;
  nativeBuildInputs = old.nativeBuildInputs ++ [ shaderSlang pkgs.python3Packages.sphinx-design ];
  postFixup = (old.postFixup or "") + ''
    wrapProgram $out/bin/kitty --suffix PATH : ${pkgs.lib.makeBinPath [ shaderSlang ]}
  '';
})
