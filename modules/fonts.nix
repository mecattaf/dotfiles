{ pkgs, ... }:
{
  fonts.packages = with pkgs; [
    maple-mono.NF
    nerd-fonts.jetbrains-mono
    google-fonts
    noto-fonts-color-emoji
    sf-pro
    sfmono-liga
    anthropic-mono-nerd
    anthropic-ui
  ];

  # WOFF2 also reports TrueType. Reject web fonts by path before family resolution.
  fonts.fontconfig.localConf = ''
    <?xml version='1.0'?>
    <!DOCTYPE fontconfig SYSTEM 'urn:fontconfig:fonts.dtd'>
    <fontconfig>
      <selectfont>
        <rejectfont>
          <glob>*/share/webfonts/*</glob>
          <glob>*.woff2</glob>
          <glob>*.woff</glob>
        </rejectfont>
      </selectfont>
    </fontconfig>
  '';

  fonts.fontconfig.defaultFonts = {
    sansSerif = [
      "Anthropic Sans"
      "SF Pro Display"
      "SF Pro Text"
    ];
    serif = [
      "Anthropic Serif"
      "Source Serif 4"
    ];
    monospace = [
      "AnthropicMono Nerd Font"
      "Liga SFMono Nerd Font"
    ];
    emoji = [ "Noto Color Emoji" ];
  };
}
