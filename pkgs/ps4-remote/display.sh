# Called through runtime-test. Share one private directory for X authorization and the viewer socket.
umask 077
work=$(mktemp -d /tmp/chiaki-ps4.XXXXXXXX)
trap 'rm -f -- "$work/view.sock" "$work/Xauthority" && rmdir -- "$work"' EXIT
export DISPLAY=:143 XAUTHORITY="$work/Xauthority"
export QT_QPA_PLATFORM=xcb SDL_AUDIODRIVER=dummy
export VK_DRIVER_FILES=/run/opengl-driver/share/vulkan/icd.d/lvp_icd.x86_64.json
export LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2
touch "$XAUTHORITY"
printf 'add %s . %s\n' "$DISPLAY" "$(mcookie)" | xauth -q
printf 'Private NAS display: %s/view.sock\n' "$work" >&2
# xinit waits for X and closes the server when the foreground client exits.
bwrap --die-with-parent --bind / / --dev-bind /dev /dev --tmpfs /tmp --perms 01777 --dir /tmp/.X11-unix --bind "$work" "$work" -- \
  xinit "$CHIAKI" "$@" -- "$XVNC" "$DISPLAY" -auth "$XAUTHORITY" -nolisten tcp \
  -geometry 1360x850 -depth 24 -rfbport -1 -rfbunixpath "$work/view.sock" \
  -rfbunixmode 0600 -SecurityTypes None -AcceptCutText=0 -SendCutText=0
