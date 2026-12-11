{
  lib,
  fetchurl,
  agents,
}:
# The catalog lagged these official releases on 2026-12-11. Reuse its recipes
# and patches; a catalog version at or above these targets takes over again.
{
  codex =
    if lib.versionOlder agents.codex.version "0.177.1" then
      agents.codex.override {
        version = "0.177.1";
        hash = "sha256-n6pZ7ZZAmWEpQPSavk2SpHnJ85xKPnItNott/hgXn3A=";
        # Cargo.lock still selects the catalog's pinned V8 152.2.0.
        cargoVendor.cargoHash = "sha256-4XOkig02TrRv/AKcyG9YHr28cKuBEi1SM35sNDNWlzA=";
      }
    else
      agents.codex;

  claude-code =
    if lib.versionOlder agents.claude-code.version "2.1.346" then
      agents.claude-code.overrideAttrs {
        version = "2.1.346";
        src = fetchurl {
          url = "https://storage.googleapis.com/claude-code-dist-86c565f3-f756-42ad-8dfa-d59b1c096819/claude-code-releases/2.1.346/linux-x64/claude";
          # Anthropic's 2.1.346 manifest.json, platforms.linux-x64.checksum.
          sha256 = "b76dfbed1b73751a5485bb8d44ea15325854909ac82010a77143b6210c220d06";
        };
      }
    else
      agents.claude-code;
}
