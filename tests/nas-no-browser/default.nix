# No browser may be in the NAS's system closure (hosts/nas/no-browser.nix).
{
  pkgs,
  self,
  ...
}:
let
  nas = self.nixosConfigurations.nas;
  env = nas.config.environment.sessionVariables;
in
assert env.PLAYWRIGHT_BROWSERS_PATH == "/var/empty/no-browser-on-the-nas";
assert env.PUPPETEER_CACHE_DIR == env.PLAYWRIGHT_BROWSERS_PATH;
assert env.PUPPETEER_SKIP_DOWNLOAD == "1";
pkgs.runCommand "nas-no-browser"
  {
    closure = pkgs.closureInfo { rootPaths = [ nas.config.system.build.toplevel ]; };
  }
  ''
    test -s "$closure/store-paths"
    # A name counts from its start or after a dash, so chromaprint passes.
    if grep -E '^/nix/store/[^-]+-([^/]*-)?(chromium|google-chrome|playwright|puppeteer|headless-shell|firefox|webkit)' \
      "$closure/store-paths"; then
      echo "a browser is in the NAS closure; nix why-depends shows what pulls it in" >&2
      exit 1
    fi
    touch "$out"
  ''
