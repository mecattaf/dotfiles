-- Tell the hc (Herdr) terminal that nvim is its running program, through
-- OSC 7501, the Program Status Protocol herdr-core reads. hc stores what a
-- program reports and guesses nothing, so without this a terminal running nvim
-- has no status. With it, the terminal's status says app=nvim, as an agent's
-- says app=claude-code, and domicile-terminal lists it as that terminal's
-- program (its `agent` field).
--
-- Only in an hc terminal, and only when the interactive fish shell started
-- nvim. An agent's prompt editor (Claude Code's Ctrl+G) is started by the
-- agent: the terminal's root record is the agent's own, and a report or a
-- clear from nvim would replace it.
--
-- One root record: idle on UI attach and on resume, cleared on suspend and on
-- exit. hc also clears it once fish is back in the foreground, so a killed
-- nvim leaves no record. As after Claude Code, the first report marks the
-- terminal as reporting for good (hc 0.1.23): hc then wraps an agent's
-- `hc send` text in <hc from=...> tags, which fish rejects, and
-- `hc interrupt` presses Esc rather than Ctrl+C there.
local M = {}

local function comm(pid)
  local ok, lines = pcall(vim.fn.readfile, ('/proc/%d/comm'):format(pid))
  return ok and lines[1] or nil
end

local function parent(pid)
  local ok, lines = pcall(vim.fn.readfile, ('/proc/%d/stat'):format(pid))
  -- The fields after the command name, which ends at the last ')'.
  local rest = ok and lines[1] and lines[1]:match('.*%)%s+(.*)')
  return rest and tonumber(rest:match('^%S+%s+(%d+)'))
end

local function started_by_fish()
  -- The config runs in the server; since Nvim 0.10 its parent is the separate
  -- TUI process, whose parent is what started nvim.
  local pid = vim.uv.os_getppid()
  if comm(pid) == 'nvim' then
    pid = parent(pid)
  end
  return pid ~= nil and comm(pid) == 'fish'
end

local function send(fields)
  vim.api.nvim_ui_send(('\027]7501;%s\027\\'):format(fields))
end

function M.setup()
  if not vim.env.HC_TERMINAL_ID or not started_by_fish() then
    return
  end
  local group = vim.api.nvim_create_augroup('ProgramStatus', { clear = true })
  vim.api.nvim_create_autocmd({ 'UIEnter', 'VimResume' }, {
    group = group,
    callback = function() send('state=idle:app=nvim') end,
  })
  vim.api.nvim_create_autocmd({ 'VimSuspend', 'VimLeavePre' }, {
    group = group,
    callback = function() send('state=clear') end,
  })
end

return M
