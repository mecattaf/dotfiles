local opt = vim.opt
local g = vim.g

-- basic
opt.scrolloff = 3
opt.mouse = 'a'
opt.title = true
opt.titlestring = 'nvim %f'

-- NAS copies go to the laptop's Kitty clipboard, not a NAS display provider.
-- hc supplies HC_TERMINAL_ID to every terminal it runs, so `vi` in a Herdr pane
-- and Claude Code's prompt editor both take this provider. Retain the older
-- remote markers for their existing callers. Local Kitty scrollback keeps
-- normal local providers even if it inherited a remote marker.
--
-- Copy-only keeps yank/delete -> p immediate through a per-editor cache.
-- Application clipboard reads remain Kitty's prompted policy and Nvim's
-- bundled OSC52 reader can wait 1 s + 9 s. Use Kitty's user paste for the
-- current client selection.
--
-- A whole-line yank reaches the provider as { ..., '' } with regtype 'V'
-- (measured on the 8cf5599 pin), i.e. the text plus a final newline, which
-- pastes as an extra empty line in a browser or a prompt. Only the OSC52 write
-- drops that last ''; the cache keeps it, so yy -> p still puts whole lines.
if vim.env.KITTY_SCROLLBACK_NVIM ~= 'true'
    and (vim.env.HC_TERMINAL_ID or vim.env.HERDR_ENV or vim.env.SSH_TTY
      or vim.env.DSH_EDITOR_ROOT) then
  local ok, osc52 = pcall(require, 'vim.ui.clipboard.osc52')
  if ok then
    local cache = {}

    local function copy(reg)
      return function(lines, regtype)
        cache[reg] = { lines, regtype }
        local sent = lines
        if regtype == 'V' and #lines > 1 and lines[#lines] == '' then
          sent = vim.list_slice(lines, 1, #lines - 1)
        end
        osc52.copy(reg)(sent, regtype)
      end
    end

    local function paste(reg)
      return function()
        return cache[reg] or { {}, 'v' }
      end
    end

    vim.g.clipboard = {
      name = 'osc52-copy-only',
      copy = { ['+'] = copy('+'), ['*'] = copy('*') },
      paste = { ['+'] = paste('+'), ['*'] = paste('*') },
    }
  end
end

opt.clipboard = 'unnamedplus'
-- Crash recovery (swap) lives in Neovim's state directory, not in /tmp. This
-- does not write changes to the source file.
local swap_dir = vim.fn.stdpath('state') .. '/swap'
vim.fn.mkdir(swap_dir, 'p', 448)
opt.directory = swap_dir .. '//'
opt.swapfile = true
opt.undofile = true
opt.autoread = true
-- opt.cmdheight = 0
opt.showmode = false
opt.cursorline = true
opt.termguicolors = true

-- timeout stuff
opt.updatetime = 100
opt.timeout = true
opt.timeoutlen = 300
opt.ttimeoutlen = 0

-- status, tab, number, sign line
opt.ruler = false
opt.laststatus = 3
opt.showtabline = 2
opt.number = true
opt.numberwidth = 1
opt.relativenumber = false
opt.signcolumn = "yes"

-- window, buffer, tabs
opt.switchbuf = "newtab"
opt.splitbelow = true
opt.splitright = true
opt.fillchars = {
  eob = " ",
  diff = " ",
  msgsep = " "
}

-- text formatting
opt.expandtab = true
opt.shiftwidth = 2
opt.tabstop = 2
opt.smartindent = true
opt.showmatch = true
opt.smartcase = true
opt.whichwrap:append "<>[]hl"

-- shift-arrow text selection (text-box muscle memory)
opt.selectmode = 'key'
opt.keymodel = 'startsel,stopsel'

-- remove intro
opt.shortmess:append "sI"

-- disable inbuilt vim plugins
local built_ins = {
  "2html_plugin",
  "getscript",
  "getscriptPlugin",
  "gzip",
  "logipat",
  "netrw",
  "netrwPlugin",
  "netrwSettings",
  "netrwFileHandlers",
  "matchit",
  "tar",
  "tarPlugin",
  "rrhelper",
  "spellfile_plugin",
  "vimball",
  "vimballPlugin",
  "zip",
  "zipPlugin",
}

for _, plugin in pairs(built_ins) do
  g["loaded_" .. plugin] = 1
end
