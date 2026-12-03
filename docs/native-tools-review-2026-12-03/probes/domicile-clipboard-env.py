import os, json, pathlib, sys
keys=['HOME','PATH','USER','LOGNAME','LANG','LC_ALL','XDG_RUNTIME_DIR','XDG_CONFIG_HOME','XDG_CACHE_HOME','XDG_STATE_HOME','XDG_DATA_HOME','XDG_DATA_DIRS','XDG_CONFIG_DIRS','WAYLAND_DISPLAY','DISPLAY','DBUS_SESSION_BUS_ADDRESS','FONTCONFIG_FILE','FONTCONFIG_PATH','LOCALE_ARCHIVE','TZDIR','LD_LIBRARY_PATH']
pathlib.Path(sys.argv[1]).write_text(json.dumps({key:os.environ[key] for key in keys if key in os.environ},indent=2)+'\n')
