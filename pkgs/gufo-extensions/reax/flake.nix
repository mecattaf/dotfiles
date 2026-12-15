{
  description = "Gufo 0.41.0 with the unqualified native REAX reference extension";
  inputs.gufo.url = "github:gufo-org/gufo/06aea4c2a05a199eb053e10a14ec6ee4b858673f";
  outputs = { self, gufo }:
    let
      # Only the native module's actual source and retained licence inputs.
      # Gufo's pinned withExtensionModules accepts source paths directly.
      moduleSource = builtins.path {
        path = self.outPath;
        name = "reax-native-module-source";
        filter = path: type:
          let
            root = toString self.outPath;
            relative = builtins.substring
              (builtins.stringLength root + 1)
              (builtins.stringLength path) path;
          in path == root
            || builtins.elem relative [ "extension.cmake" "extension.json" "LICENSE" "NOTICE" ]
            || builtins.match "(src|LICENSES)(/.*)?" relative != null;
      };
    in {
    packages.x86_64-linux.default = gufo.lib.x86_64-linux.withExtensionModules {
      gufo = gufo.packages.x86_64-linux.release;
      extensions = [ moduleSource ];
    };
  };
}
