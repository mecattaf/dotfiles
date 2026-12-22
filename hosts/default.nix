{ inputs }:
{
  client = { };
  nas = {
    nixpkgs = inputs.nixpkgs-stable;
    homeManager = inputs.home-manager-nas;
  };
  ps4-dummy.homeManager = null;
  strix-coordinator = { };
  strix-worker = { };
}
