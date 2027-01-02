# What the nightly update keeps at the latest version (docs/fleet.md).
# Names only. Put a # before a name to hold it: an input keeps the version it
# has, a package or command takes the one in the slower base nixpkgs.
{
  # From the fast nixpkgs channel, replaced everywhere.
  packages = [
    "aria2"
    "cloudflared"
    "eza"
    "fish"
    "gh"
    "google-chrome"
    "google-cloud-sdk"
    "kitty"
    "llama-swap"
    "mpv"
    "neovim-unwrapped"
    "tailscale"
    "uv"
    "vlc"
    "wrangler"
    "yt-dlp"
    "zoxide"
  ];

  # From the same channel, but only where a person or an agent runs them
  # (`pkgs.rolling`). Other packages build against these, so replacing them
  # everywhere would rebuild half the system.
  commands = [
    "bubblewrap"
    "ffmpeg-full"
    "fzf"
    "git"
    "git-lfs"
    "imagemagick"
    "jq"
    "nautilus"
    "python3Packages" # hf
    "ripgrep"
    "yq-go"
  ];

  # Flake inputs that follow their branch.
  # llm-agents: Claude Code, Codex, OpenCode, Antigravity, dsh, herdr-core.
  branches = [
    "nixpkgs-fresh"
    "llm-agents"
    "domicile" # its `release` branch: published versions only
    "microvm"
    "agency"
  ];

  # Flake inputs that follow finished GitHub releases. One line moves together
  # or not at all.
  releases = [
    [
      "gufo"
      "call-diarization-gufo-extension"
      "granite-gufo-extension"
      "hy4-gufo-extension"
      "muse-glimmer-gufo-extension"
      "privacy-filter-gufo-extension"
      "qwen3-embedding-8b-gufo-extension"
      "qwen3-guard-gufo-extension"
      "vibevoice-asr-gufo-extension"
    ]
    [ "multi-gufo" ]
  ];
}
