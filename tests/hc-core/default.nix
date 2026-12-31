{ pkgs, configurations }:
# hc on the brain host (home/herdr-core.nix, modules/herdr-core.nix): eval
# asserts on the real NAS config, then the rendered unit and the config link
# are read back. The live behaviour (config, start, 7501 status, stop,
# hc-restart-clean) is tests/hc-core/smoke.sh, run under runtime-test.
let
  inherit (pkgs) lib;
  nas = configurations.nas.config;
  hm = nas.home-manager.users.tom;
  svc = hm.systemd.user.services.hc-core;
  herdr-core = configurations.nas.pkgs.llm-agents.herdr-core;
  homeOf = name: configurations.${name}.config.home-manager.users.tom;
  # The repo's config, as hc reads it; hc 0.1.22 and 0.1.23 have exactly these 11
  # keys (crates/herdr-core/src/config.rs) and ignores unknown ones silently.
  toml = builtins.fromTOML (builtins.readFile ../../home/dot_config/herdr-core/config.toml);
  knownKeys = [
    "shell"
    "detach_key"
    "wait_timeout"
    "notes"
    "notes_quiet"
    "draft_wait"
    "headless"
    "history_mb"
    "restore_screen"
    "socket"
    "machine_timeout"
  ];
  configLink = hm.xdg.configFile."herdr-core/config.toml".source;
  unit = hm.xdg.configFile."systemd/user/hc-core.service".source;
  seat = homeOf "client";
  relay = seat.systemd.user.services.hc-core;
  sameAs = name: relay.Service.${name} == svc.Service.${name};
  relayConfig = builtins.fromTOML (builtins.readFile ../../home/dot_config/herdr-core/client.toml);
in
# hc's own transient units supervise; a unit that restarts, stops or wraps the
# core fights them (home/herdr-core.nix). The NAS unit is read back below; the
# seat's relay follows the same rules.
assert lib.all sameAs [
  "Type"
  "RemainAfterExit"
  "KillMode"
  "OOMPolicy"
  "WorkingDirectory"
];
assert relay.Unit.X-SwitchMethod == svc.Unit.X-SwitchMethod;
assert lib.all
  (
    service:
    !(service ? Restart)
    && !(service ? ExecStop)
    && !(service ? MemoryMax)
    && !(service ? MemoryHigh)
    # Home Manager fills Environment with [ ] by default: no value may be set.
    && (service.Environment or [ ]) == [ ]
  )
  [
    svc.Service
    relay.Service
  ];
# Terminals inherit the core's environment: no token and no session identity of
# whoever started it.
assert lib.all (name: lib.elem name svc.Service.UnsetEnvironment) [
  "CLOUDFLARE_API_TOKEN"
  "CLAUDECODE"
  "CLAUDE_CODE_SESSION_ID"
  "CLAUDE_CODE_MESSAGING_TOKEN"
  "CODEX_THREAD_ID"
  "DSH_SESSION_ID"
  "HC_SESSION"
  "HC_SOCKET"
];
assert lib.subtractLists relay.Service.UnsetEnvironment svc.Service.UnsetEnvironment == [ ];
# Both cores speak to the same person, and hc ignores a misspelled key silently.
assert relayConfig.shell == toml.shell && relayConfig.detach_key == toml.detach_key;
assert lib.subtractLists knownKeys (lib.attrNames toml ++ lib.attrNames relayConfig) == [ ];
pkgs.runCommand "hc-core" { nativeBuildInputs = [ pkgs.dash ]; } ''
  set -eu
  unit=${unit}
  for line in Type=oneshot RemainAfterExit=true KillMode=process OOMPolicy=continue \
              X-SwitchMethod=keep-old WorkingDirectory=%h WantedBy=default.target \
              'ExecStart=${herdr-core}/bin/herdr-core server start'; do
    grep -qxF "$line" "$unit" || { echo "hc-core.service lacks: $line"; cat "$unit"; exit 1; }
  done
  for key in Restart ExecStop Environment ManagedOOMPreference; do
    if grep -q "^$key=" "$unit"; then echo "hc-core.service must not set $key"; cat "$unit"; exit 1; fi
  done
  grep -Eq '^UnsetEnvironment=(.* )?CLAUDECODE( .*)?$' "$unit" \
    || { echo "hc-core.service does not unset CLAUDECODE"; cat "$unit"; exit 1; }
  # A single-file raw link into the checkout, never a store copy (hot edit).
  test "$(readlink ${configLink})" = /home/tom/mecattaf/dotfiles/home/dot_config/herdr-core/config.toml
  dash -n ${../../home/dot_local/bin/hc-restart-clean}
  touch $out
''
