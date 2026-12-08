vim.env.NVIM_APPNAME='nvim-remote'
vim.api.nvim_ui_send=function(_) end
local results={}
for _,mode in ipairs({'internal','copy-only-provider'}) do
  dofile('/tmp/dotfiles-efficiency-audit-20261203/native-source/home/dot_config/nvim/lua/options.lua')
  vim.o.clipboard=mode=='internal' and '' or 'unnamedplus'
  vim.cmd('enew!')
  vim.api.nvim_buf_set_lines(0,0,-1,false,{'ACKNOWLEDGED-REMOTE ORIGINAL'})
  vim.cmd('normal! ddp')
  results[#results+1]={mode=mode,lines=vim.api.nvim_buf_get_lines(0,0,-1,false),register=vim.fn.getreg('+',1,true),regtype=vim.fn.getregtype('+')}
end
print(vim.json.encode(results))
vim.cmd('qa!')
