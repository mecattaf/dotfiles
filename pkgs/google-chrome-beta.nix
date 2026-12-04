{
  google-chrome,
  fetchurl,
  lib,
  testers,
}:
# Chrome 160 is on Google's Beta channel. Reuse the pinned nixpkgs packager;
# it has no channel option. Keep the existing desktop/CLI entry points usable.
google-chrome.overrideAttrs (
  finalAttrs: old: {
    pname = "google-chrome-beta";
    version = "160.0.8195.7";
    src = fetchurl {
      url = "https://dl.google.com/linux/chrome/deb/pool/main/g/google-chrome-beta/google-chrome-beta_${finalAttrs.version}-1_amd64.deb";
      hash = "sha256-Dw4TiK7Mpr/KcWI0eM3gaRicSw8Iut7gslkCz5YDSUs=";
    };
    installPhase =
      lib.replaceStrings
        [ "appname=chrome\n" "dist=stable\n" "applications/com.google.Chrome.desktop" ]
        [ "appname=chrome-beta\n" "dist=beta\n" "applications/com.google.Chrome.beta.desktop" ]
        old.installPhase;
    postInstall = ''
      ln -s google-chrome-beta "$out/bin/google-chrome-stable"
      ln -s google-chrome-beta "$out/bin/google-chrome"
      ln -s google-chrome-beta.desktop "$out/share/applications/google-chrome.desktop"
      ln -s com.google.Chrome.beta.desktop "$out/share/applications/com.google.Chrome.desktop"
      for icon in "$out"/share/icons/hicolor/*/apps/google-chrome-beta.png; do
        ln -s google-chrome-beta.png "''${icon%-beta.png}.png"
      done
    '';
    meta = old.meta // {
      description = "Google Chrome Beta web browser";
      mainProgram = "google-chrome-beta";
      platforms = [ "x86_64-linux" ];
    };
    passthru.tests.version = testers.testVersion { package = finalAttrs.finalPackage; };
  }
)
