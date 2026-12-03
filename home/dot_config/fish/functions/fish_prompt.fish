# The same two-line face as the old prompt: blue full path, orange arrow.
# No SSH labels: hc owns the remote connection. Fish owns failure status and
# ordinary command history; neither Starship nor Atuin is involved.
function fish_prompt
    set -l previous_pipeline $pipestatus
    set -lx __fish_last_status $status
    set -l normal (set_color normal)
    set -l error_color (set_color red)
    set -l rendered_status (__fish_print_pipestatus '[' ']' '|' "$error_color" "$error_color" $previous_pipeline)

    printf '\n%s%s%s \n' (set_color blue) (prompt_pwd --dir-length=0) "$normal"
    if test -n "$rendered_status"
        printf '%s ' "$rendered_status"
    end
    printf '%s❯%s ' (set_color DA7756) "$normal"
end
