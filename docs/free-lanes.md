# Provider access and seats

Inspect [dsh policy](../pkgs/dsh/config.nix), [route selection](../pkgs/dsh/routes.nix), [provider declarations](../pkgs/dsh/cloud-providers.nix), [Home Manager](../home/dsh.nix), [credential slots](../pkgs/dsh/credentials.nix), [secret delivery](../modules/agent-credentials.nix) and [seat selection](../home/dot_local/bin/seats). Verify the effective login, provider, model and slot before changing a route. Use explicit dsh profiles for plugins. Keep Claude and Codex accounts, home directories and writable preferences isolated.

- OpenCode Zen's free models run through OpenCode alone: `timeout 300 opencode run --standalone -m opencode/deepseek-v4.1-flash-free "…"`. No key is needed, and its config denies edits and shell.
- Sensitive inputs stay on [local Gufo](gufo-demand.md). Hosted tiers can retain inputs. Never send private recordings or notes as test prompts.
- A free allowance can become billable. Get Tom's explicit consent before enabling metered credentials. Leave `mySecrets.cloudflareWorkersAi.enable` off by default. Check actual provider limits when needed. A historical price table or missing balance is insufficient.
- Keep secrets encrypted. Inspect names and presence only. Preserve scoped injection and child-process filtering. Never dump a live environment, copy credentials to compute or fall back to a broader token. For rotation consult [REKEY](../REKEY.md).
- Run the relevant `dsh-config`, `dsh-plugins`, `dsh-mnemon` or `seats` check using fixtures. A mock success cannot establish provider availability.
