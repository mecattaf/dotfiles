{
  description = "Gufo 0.41.0 with the unqualified native REAX reference extension";
  inputs.gufo.url = "github:gufo-org/gufo/06aea4c2a05a199eb053e10a14ec6ee4b858673f";
  outputs = { self, gufo }: {
    packages.x86_64-linux.default = gufo.lib.x86_64-linux.withExtensionModules {
      gufo = gufo.packages.x86_64-linux.release;
      extensions = [ self ];
    };
  };
}
