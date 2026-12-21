# Claude capacity

The [hermetic suite](../../tests/claude-capacity/test-claude-capacity.py) has **23 cases**. The `claude-capacity` flake check compares its reported count with this page. Reconcile changes with the actual cases.

[The probe](../../home/dot_local/bin/claude-capacity) in `--check` mode returns 0 for headroom, 1 for measured exhaustion and 2 for unknown. Never infer capacity from the display mode's exit status. Test with the fixture credentials in the sandbox.
