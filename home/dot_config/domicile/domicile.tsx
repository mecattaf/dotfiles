// Upstream Manganese, with Tom's application and window-management shortcuts.
import type { ThemeConfig } from "@domicile-desktop/sdk/config";
import { runManganese } from "@domicile-desktop/manganese";
import {
  DEFAULT_KEYBINDINGS,
  brightness,
  clearNotifications,
  clipboard,
  exec,
  floating,
  focus,
  fullscreen,
  group,
  layout,
  move,
  scratchpad,
  split,
  volume,
} from "@domicile-desktop/manganese-window-management/keyboard/commands";
import { ownedChords } from "@domicile-desktop/sdk/own-keybindings";

// Keep Manganese's Settings schema and default bar, styling and behavior.
export { options } from "@domicile-desktop/manganese";

const upperPanel = "drm-21536134253248512";
const lowerPanel = "drm-21536134253248513";
const external5k = "drm-1886053529622275";
const external5kScale = 2;

// Keep Manganese's Meta+j/k directional focus, including crossing screens at
// the edge. The former direct output jump and size-preset/workspace-mode
// cycles belonged to Imagine; the shell now uses upstream window management.
const reserved = new Set([
  "Meta+w", "Meta+s", "Meta+Up", "Meta+Down",
  "Meta+Shift+Up", "Meta+Shift+Down",
  "Meta+f", "Meta+Shift+f", "Meta+g", "Meta+Shift+g",
]);
const kept = Object.fromEntries(
  Object.entries(DEFAULT_KEYBINDINGS).filter(([chord]) => !reserved.has(chord)),
);
const keybindings = {
  ...kept,
  "Meta+Return": exec("domicile-apps", "terminal"),
  "Meta+Shift+Return": exec("domicile-apps", "rescue"),
  "Control+n": exec("domicile-apps", "chrome"),
  "Control+Shift+n": exec("domicile-apps", "chrome", "--incognito"),
  "Meta+n": exec("domicile-apps", "chrome"),
  "Meta+Control+n": exec("domicile-apps", "chrome", "--incognito"),
  "Meta+e": exec("domicile-apps", "files"),
  "Meta+v": clipboard(),
  "Meta+Control+v": split("v"),
  "Meta+Tab": floating(),
  "Meta+Shift+Tab": focus("mode_toggle"),
  "Meta+Control+t": layout("tabbed"),
  "Meta+Control+Shift+s": layout("stacking"),
  "Meta+Control+e": layout("toggle split"),
  "Meta+equal": fullscreen(),
  "Meta+Control+g": group(),
  "Meta+minus": scratchpad(),
  "Meta+bracketleft": move("left"),
  "Meta+bracketright": move("right"),
  "Meta+o": clearNotifications(),
  F6: volume("mute"),
  F7: volume("down"),
  F8: volume("up"),
  // The installed native mixer replaces the custom paired-device menu.
  F9: exec("pavucontrol"),
  F1: brightness("down"),
  F2: brightness("up"),
  // Native display power preserves placement and brightness on wake.
  F10: exec("domicile", "wake-displays"),
  "Shift+F10": exec("domicile", "sleep-displays"),
  F3: exec("playerctl", "play-pause"),
  F4: exec("playerctl", "previous"),
  F5: exec("playerctl", "next"),
  XF86AudioPlay: exec("playerctl", "play-pause"),
  XF86AudioPrev: exec("playerctl", "previous"),
  XF86AudioNext: exec("playerctl", "next"),
  // Manganese owns the regular XF86 brightness bindings. Custom fine steps,
  // maximum brightness (Shift+F2), and the Shift+F9 recording menu are unbound.
};
ownedChords({ keybindings });

// Donor behavior for the future Imagine shell: keep the desktop unobstructed.
// An empty bar also lets Manganese expose its sharing indicator elsewhere.
export const Shell = runManganese({
  bar: { left: [], center: [], right: [] },
  keybindings: { keybindings },
});
// Also used when Manganese or an application asks for the configured terminal.
export const terminal = ["domicile-apps", "terminal"];
export const shell_options = {
  brightness: { automatic: false },
  effects: { windows: false },
  font: "Anthropic Sans",
  wallpaper: { rotate: false },
};

// Restore the seat's Noir accent and installed fonts through upstream options.
// Manganese still owns the bar, window decorations and all shell behavior.
export const theme: ThemeConfig = {
  mode: "dark",
  reduced_motion: true,
  accent_color: "#555451",
  font_name: "Anthropic Sans 11",
  monospace_font_name: "AnthropicMono Nerd Font 11",
  cursor_theme: "Bibata-Modern-Classic",
  cursor_size: 48,
};

// More specific external-monitor profiles precede the laptop-only fallbacks.
// Keep the Duo's original 2x scale and vertical stack on monitor hotplug.
// The PA27JCV sits to the right of the upper panel, with their tops aligned.
export const output = {
  profiles: [
    {
      name: "Duo5k",
      displays: [
        { display: upperPanel, mode: [2880, 1800], scale: 2, position: [0, 0] },
        { display: lowerPanel, mode: [2880, 1800], scale: 2, position: [0, 900] },
        { display: external5k, mode: [5120, 2880], scale: external5kScale, position: [1440, 0] },
      ],
    },
    {
      name: "DuoDocked5k",
      displays: [
        { display: upperPanel, mode: [2880, 1800], scale: 2, position: [0, 0] },
        { display: external5k, mode: [5120, 2880], scale: external5kScale, position: [1440, 0] },
      ],
    },
    {
      name: "Duo",
      displays: [
        { display: upperPanel, scale: 2, position: [0, 0] },
        { display: lowerPanel, scale: 2, position: [0, 900] },
      ],
    },
    {
      name: "DuoDocked",
      displays: [{ display: upperPanel, scale: 2, position: [0, 0] }],
    },
  ],
};
export const input = {
  // Keep the quick held-key response in native clients and browser pages.
  keyboard: { repeat: { delay_ms: 200, rate: 25 } },
  "touchpad": {
    "tap": true,
    "tap_button_map": "lrm",
    "tap_drag": true,
    "drag_lock": false,
    "natural_scroll": true,
    "accel_profile": "adaptive",
    "speed": 0,
    "click_method": "clickfinger",
    "middle_emulation": false,
    "scroll_method": "two_finger",
    "scroll_factor": 1,
    "scroll_acceleration": false,
    "disable_while_typing": "libinput",
    "typing_pause_ms": 200,
    "typing_repeat_pause_ms": 500
  },
  "mouse": {
    "accel_profile": "flat",
    "speed": 0,
    "natural_scroll": false,
    "middle_emulation": false,
    "scroll_factor": 1
  },
  pointers: [
    { device: "ELAN9008:00 04F3:425B", display: upperPanel },
    { device: "ELAN9008:00 04F3:425B Stylus", display: upperPanel },
    { device: "ELAN9009:00 04F3:425A", display: lowerPanel },
    { device: "ELAN9009:00 04F3:425A Stylus", display: lowerPanel },
  ],
};

// Upstream runs these once per compositor, not on shell reload or engine rejoin.
// Empty on purpose: a fresh Domicile start opens no windows (#733).
export const startup = {
  commands: [],
};
