{ writers, python3Packages }:
# keyring-unlock — unlock the seat's gnome-keyring without a GUI prompt.
# greetd logs the seat in without a password, so nothing else unlocks
# Default_Keyring and Chrome waits on a prompt. modules/keyring-autounlock.nix
# runs it at boot; `keyring-unlock` in a terminal does the same by hand.
# The password is read from the tty (or stdin), never argv, and passed to
# gnome-keyring's UnlockWithMasterPassword on the session bus. Exit 0 only when
# the collection reports Locked=false. throwaway_test.py proves wrong/right/
# idempotent on a disposable collection without touching the real keyring
# (run 2026-09-14: wrong -> rc 1 still locked; right -> rc 0 unlocked).
writers.writePython3Bin "keyring-unlock" {
  libraries = [ python3Packages.jeepney ];
  flakeIgnore = [
    "E501"
    "E401"
    "E701"
    "E702"
    "E731"
  ];
} (builtins.readFile ./keyring_unlock.py)
