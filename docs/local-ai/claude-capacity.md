# Claude capacity

[The probe](../../home/dot_local/bin/claude-capacity) in `--check` mode returns 0 for headroom, 1 for measured exhaustion and 2 for unknown. Never infer capacity from the display mode's exit status. Run the [offline tests](../../tests/claude-capacity/test-claude-capacity.py) with the flake check.
