# The launcher runs this once on a normal Imagine login. Only fixed display
# features can cross from the editable config into the engine command line.
.shell_options.browser_flags as $prefs
| ["OverlayScrollbar", "RootScrollbarFollowsBrowserTheme"] as $allowed
| ["enabled", "disabled"]
| map(. as $state
    | [$allowed[] | select($prefs[.] == $state)
        | if . == "OverlayScrollbar" and $state == "enabled" then . + ":mode/overlay" else . end]
    | select(length > 0)
    | (if $state == "enabled" then "--enable-features=" else "--disable-features=" end) + join(","))
| join(" ")
