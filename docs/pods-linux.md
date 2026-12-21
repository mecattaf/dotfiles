# AirPods on the Zenbook

The seat imports `home/pods-linux.nix` with `services.pods-linux.enable`
off. No daemon, package, dictation binding or widget is installed.
Enabling speech input requires Tom’s explicit approval.

The module takes a private package and TOML settings. Its optional
`pods` backend requires `services.pods`. Before enabling it, test audio,
clipboard and Wayland access under the user service’s sandbox.

The [original experiment](https://github.com/mecattaf/dotfiles/pull/863)
includes a Manganese example. Imagine ships separately.
