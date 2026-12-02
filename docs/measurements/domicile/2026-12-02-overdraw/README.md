# Hardware overdraw diagnostic — 2 December 2026

These are actual Intel i915 hardware screenshots requested in Domicile issue2458. Both show only a controlled native Kitty fixture on the upper internal display. No user chat, other application content, URLs or attachment metadata is included.

The desktop ran stable source `69f8aa8c7636cf70618ec5fdc1101c4ec274ec3d`, optimized official engine `3838b3952586c35f45dcd042f90bbca7ae873fc9` / `sd45f23979f04`, Chromium160.0.8179.0, and upstream Manganese with personal shortcuts. Hardware is the Zenbook Duo / Intel8086:7d55, i915. This build does not contain the six open performance-wave PRs.

## Method

The production desktop was briefly restarted with `DOMICILE_ENGINE_ARGS=--show-overdraw-feedback`. A fresh owned Kitty0.50.0 used background opacity1 and disabled cursor blinking. It filled an upper-internal workspace at1398×808 logical pixels; that output is2880×1800 at120Hz, scale2.

The static condition changes no text. The animated condition changes one character at10Hz. Each screenshot targeted the final display root and cropped an inset of this owned terminal: logical x29,y79,width1382,height792. The returned crop metadata was checked against these bounds before opening pixels; the entire crop lies within upper-internal [0,0,1440,900]. The engine crops before fitting/writing; `--fit1600` produced1600×916 PNGs. The protected external display is outside the capture.

The engine switch was verified present for both captures. Afterward the temporary runtime unit selection and payload were removed, the normal desktop restarted, the exact existing external chat attachment restored, and the diagnostic flag verified absent. No NAS/terminal backend or user-manager restart occurred.

## Observation and limits

Both the static and10Hz captures show the same broad red tint over the opaque-configured terminal background. RGB(63,0,0) accounts for more than99.7% of each image. The pinned Chromium desktop palette uses blue for2draws, green for3, light red for4, red for5, orange for6, purple for7 and wine for8+. Over a black background, the4-draw light-red tint(alpha63) is consistent with the observed RGB; blending and color transforms mean this should not be treated as an exact count for every pixel.

The [actual pinned palette](https://chromium.googlesource.com/chromium/src/+/0bbb12f005c462ba2dc56f82940d9d1820dccce6/components/viz/common/skia_helper.cc) is the desktop Chromium palette, not the older Android legend. The screenshots establish visible overdraw on the current hardware/build; they do not establish which layer owns each draw, damaged-area expansion, GPU milliseconds, power, or the benefit of unmerged fixes. Diagnostic rendering is excluded from all normal performance comparisons.

The three active primary scanout framebuffers still report XR24/modifier0x0(linear): both2880×1800 internals pitch11520 and the5120×2880 external pitch20480, all scale2. This was read separately from bound DRM atomic state.

- [Static crop](overdraw-owned-internal-static.png)
- [10Hz crop](overdraw-owned-internal-animate.png)
- [Metadata and hashes](metadata.json)
