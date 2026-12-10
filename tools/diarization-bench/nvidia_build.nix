let
  gufo = builtins.getFlake "path:/var/tmp/gufo-unlimited-svg/gufo-src";
  pkgs = import gufo.inputs.nixpkgs { system = "x86_64-linux"; };
in pkgs.mkShell {
  inputsFrom = [ gufo.packages.x86_64-linux.checked ];
  packages = with pkgs; [ shaderc vulkan-loader vulkan-headers spirv-headers sentencepiece pkg-config git python3 ];
}
