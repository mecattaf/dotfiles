let
  pkgs = (builtins.getFlake "github:NixOS/nixpkgs/7687e73ff4391c39d61e37f5628756e47bfb0cdf").legacyPackages.x86_64-linux;
in pkgs.wf-recorder.overrideAttrs (old: {
  pname = "wf-recorder-domicile-workaround";
  patches = (old.patches or []) ++ [ ./recorder-only.patch ];
})
