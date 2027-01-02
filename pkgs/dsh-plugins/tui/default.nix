{ lib, npmBundle }:
# ccch1mneyyy/dsh-TUI: the full-screen terminal chat of the `hy` profile.
# Upstream names each dsh prerelease it accepts. To update: change `version`
# here and in package-lock.json, then
# `npm install --package-lock-only --ignore-scripts --legacy-peer-deps`.
npmBundle {
  pname = "dsh-tui";
  npmName = "@deepseek-harness-tui/dsh-tui";
  version = "0.22.2";
  lockFile = ./package-lock.json;
  imports = [ "lib/bundle/index.js" ];
  meta = {
    description = "Terminal chat for DeepSeek Harness agents";
    homepage = "https://github.com/ccch1mneyyy/dsh-TUI";
    license = lib.licenses.mit;
  };
}
