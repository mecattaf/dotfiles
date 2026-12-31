# Manual tests

For default checks see [checks](../checks/default.nix). Stage a clean checkout on Strix per [fleet](../docs/fleet.md). Run each manual test there through `~/.local/bin/runtime-test -- …`. For Python suites use `python3 -B -m unittest discover -s tests/<directory>`.

- [runtime-test](runtime-test/) exercises nested namespaces. Run [the dsh mask test](dsh-bwrap/runtime-mask.py) with Python and the built `dsh.runner/bin/dsh-bwrap` path.
- [dsh-editor](dsh-editor/) launches Neovim. For the separate [UI driver](dsh-editor/native_editor_ui.py) set `KITTY_EDITOR_KITTY`, `KITTY_EDITOR_DOMICILE` and `KITTY_EDITOR_NVIM_TREE` to the candidate binaries and tree.
- [zen-worker](zen-worker/) uses a fake provider and isolated process groups. Run [navidrome-scan](navidrome-scan/test_scan.py) directly with Python for the Fish fixture.
- [initrd-handover](initrd-handover/) evaluates the cleanup command against disposable paths. [library-fetch](library-fetch/test-resume.py) takes the built fetcher and serves synthetic bytes on loopback.
- [vm](vm/live.sh) runs on NAS, not on Strix and not under runtime-test. It starts real VMs on Strix through the installed `vm`. Set `VM_GUEST` to try a guest that is not deployed yet.
- [strix-scratch](strix-scratch/) rehearses the Strix reinstall in a VM with the exact closure, and tests the purge.
- For KVM use `runtime-test --allow-kvm -- …`. The [clipboard VM](clipboard-history/vm.nix) takes the client's `pkgs` and Home Manager user configuration as `home`. Run its `.driver`. [PS4 USB boot](ps4-boot/) needs a built image.
