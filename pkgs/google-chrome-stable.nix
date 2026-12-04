{
  google-chrome,
  fetchurl,
  testers,
}:
# The client's latest public Stable release, without a nixpkgs/kernel bump.
# Keep nixpkgs' native Stable packaging and the existing signed-in profile.
google-chrome.overrideAttrs (
  finalAttrs: _old: {
    version = "158.0.8127.107";
    src = fetchurl {
      url = "https://dl.google.com/linux/chrome/deb/pool/main/g/google-chrome-stable/google-chrome-stable_${finalAttrs.version}-1_amd64.deb";
      hash = "sha256-+tgkZAzyLDDQEHlS5PpyXaMH4knjQB/85nEG6SKdbHg=";
    };
    passthru.tests.version = testers.testVersion { package = finalAttrs.finalPackage; };
  }
)
