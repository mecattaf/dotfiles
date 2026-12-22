"""A NAS-set window title must reach kitty-scrollback.nvim as data, never as Lua.

    kitty +launch tests/kitty-scrollback/title.py KITTEN NVIM

KITTEN is the seat's python/kitty_scrollback_nvim.py. Its handle_result builds
the overlay's `nvim --cmd` argv from a window with a hostile title; that argv
runs headless against a stub launch module that records what it was given.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types

kitten, nvim = sys.argv[1:3]
root = tempfile.mkdtemp()
os.makedirs(f"{root}/python")
os.makedirs(f"{root}/lua/kitty-scrollback")
shutil.copyfile(kitten, f"{root}/python/kitty_scrollback_nvim.py")
with open(f"{root}/lua/kitty-scrollback/launch.lua", "w") as f:
    f.write("return { setup_and_launch = function(data)\n"
            "  local out = assert(io.open(vim.env.KSB_RECEIVED, 'w'))\n"
            "  out:write(data)\n  out:close()\n  vim.cmd('qa!')\nend }\n")
marker, received = f"{root}/marker", f"{root}/received"

spec = importlib.util.spec_from_file_location("ksb_kitten", f"{root}/python/kitty_scrollback_nvim.py")
ksb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ksb)
ksb.get_options = lambda: types.SimpleNamespace(
    scrollback_fill_enlarged_window=False, scrollback_lines=100000, scrollback_pager="less",
    allow_remote_control="socket-only", listen_on="unix:@kitty-1", scrollback_pager_history_size=0)
ksb.get_effective_ksi_env_var = lambda opts: "enabled"
ksb.resolved_shell = lambda opts: ["/bin/sh"]
ksb.which = lambda name: nvim if name == "nvim" else "/bin/" + name

title = "x]]..tostring(vim.fn.writefile({'pwned'},'" + marker + "'))..[[y"
window = types.SimpleNamespace(
    title=title, child=types.SimpleNamespace(foreground_cwd=root),
    screen=types.SimpleNamespace(scrolled_by=0, cursor=types.SimpleNamespace(x=0, y=0), lines=40, columns=120))
launched = []
boss = types.SimpleNamespace(window_id_map={7: window}, show_error=print,
                             call_remote_control=lambda w, cmd: launched.append(cmd))
ksb.handle_result(["kitten"], "", 7, boss)
argv = list(launched[0])
subprocess.run([nvim, "--clean", "--headless"] + argv[argv.index(nvim) + 1:], timeout=30,
               env=dict(os.environ, KSB_RECEIVED=received), stdin=subprocess.DEVNULL,
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
if os.path.exists(marker):
    sys.exit("window title ran as Lua in the kitty-scrollback.nvim overlay")
with open(received) as f:
    if json.loads(f.read())["window_title"] != title:
        sys.exit("window title did not reach kitty-scrollback.nvim intact")
print("ok: hostile window title stayed data")
