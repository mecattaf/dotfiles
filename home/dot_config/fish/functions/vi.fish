function vi --description 'Native local Neovim UI for NAS files and surviving NAS buffers'
    if contains -- "$NVIM_REMOTE_ROLE" seat brain; or begin
            not set -q NVIM_REMOTE_ROLE; and contains -- (hostname) nas client
        end
        # The Herdr service PATH omits ~/.local/bin in non-login Fish.
        command "$HOME/.local/bin/nvim-remote" --directory (pwd -P) -- $argv
    else
        command nvim $argv
    end
end
