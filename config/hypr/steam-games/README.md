# steam-games

Per-Steam-AppID overlays for `scripts/steam-proton-wrap.sh`.

The wrap script follows the active Hyprland display profile. These files
only add title-specific Proton env, extra argv, or span mode.

## Steam launch options

```bash
~/.config/hypr/scripts/steam-proton-wrap.sh %command%
```

| Host / profile       | Default output | Span box when `SPAN=1`  |
| -------------------- | -------------- | ----------------------- |
| runewyrm `desk`      | DP-3 3440x1440 | 8560x1440 (three heads) |
| runewyrm `theater`   | HDMI live      | not used (one head)     |
| runewyrm `workshare` | HDMI 2560x1440 | not used (one head)     |
| forgewyrm `default`  | eDP-1 live     | not used (one head)     |

`SPAN=1` builds a bounding box from every enabled live output. Theater
and the laptop therefore stay single-screen automatically.

## Overlay format

`steam-games/<SteamAppId>.conf` is sourced. Optional `FAMILY=name` then
loads `steam-games/families/<name>.conf` first so Source / 32-bit titles
share one flag set.

| Key                                | Meaning                                             |
| ---------------------------------- | --------------------------------------------------- |
| `FAMILY`                           | shared overlay under `families/`                    |
| `SPAN`                             | `1` use combined desktop box when 2+ heads are live |
| `INJECT_SIZE`                      | append `-w WIDTH -h HEIGHT`                         |
| `EXTRA_ARGS`                       | extra argv after `%command%`                        |
| `PROTON_ENABLE_WAYLAND`            | `1` / `0`                                           |
| `PROTON_FORCE_LARGE_ADDRESS_AWARE` | 32-bit address space                                |
| `PROTON_USE_WOW64`                 | 32-bit Proton                                       |
| `GAME_AUDIO`                       | `stereo` while a surround sink is the default       |
| `VR`                               | `1` X11 Qt platform, Index HMD playback until exit  |

Force one connector:

```bash
STEAM_GAME_OUTPUT=HDMI-A-1 ~/.config/hypr/scripts/steam-proton-wrap.sh %command%
```

Disable Wine-Wayland:

```bash
NO_PROTON_WAYLAND=1 ~/.config/hypr/scripts/steam-proton-wrap.sh %command%
```

## What has an overlay

Overlays exist only where Proton needs help. Factory / cozy titles with a
native build (Factorio, most sim games here) use wrap defaults and do not
get a file.

| AppID   | Title             | Why                   |
| ------- | ----------------- | --------------------- |
| 362890  | Black Mesa        | Source + `-oldgameui` |
| 70      | Half-Life         | Source family         |
| 280     | Half-Life: Source | Source family         |
| 220     | Half-Life 2       | Source family         |
| 340     | HL2 Lost Coast    | Source family         |
| 380     | HL2 Episode One   | Source family         |
| 420     | HL2 Episode Two   | Source family         |
| 400     | Portal            | Source family         |
| 620     | Portal 2          | Source family         |
| 250820  | SteamVR           | `VR=1`                |
| 1091500 | Cyberpunk 2077    | `SPAN=1`              |
| 46270   | Star Wolves       | legacy 32-bit         |
| 4474710 | FF RESONANCE DEMO | `ffrs` family         |
| 3259780 | FF RESONANCE      | `ffrs` family         |

Add `SPAN=1` to another title if you want the same desk-triple behaviour.

## FINAL FANTASY RESONANCE

The demo (4474710) and the full game (3259780) are UE 5.6. On the
theater HDMI 7.1 sink, XAudio2 opens an 8-channel master and then a
12-channel spatial client. FAudio null-derefs in `xaudio2_9` about six
seconds in, and Unreal shows a fatal dialog. `families/ffrs.conf` sets
`GAME_AUDIO=stereo`, which switches a surround sink to HDMI stereo for
the launch and restores the display profile on exit. A sink that is
already stereo is left alone, so desk and workshare stay on the
soundbar. The full game's overlay also sets
`WINEDLLOVERRIDES=dwmapi=n,b`, which is what lets Proton load UE4SS.

## SteamVR

AppID 250820. The same launch option as the other titles:

```bash
~/.config/hypr/scripts/steam-proton-wrap.sh %command%
```

`VR=1` exports `QT_QPA_PLATFORM=xcb` and clears `QT_QPA_PLATFORMTHEME`.
The desktop status window is `vrmonitor`. This session sets Qt to
Wayland, and the SteamVR build only includes the X11 plugin, so without
that variable the window aborts and room setup has no desktop control.
The headset picture does not use that window.

Playback moves to the Navi port whose EDID name is `Index HMD`
(`output:hdmi-stereo` on this 7900). The USB "Valve VR Radio & HMD Mic"
card is the microphone, and its profiles have no sink. On exit the
script puts the GPU card profile back and runs `display-audio.sh restore`, so desk and workshare return to the soundbar and theater
returns to HDMI 7.1.

When the saved display profile is `theater`, the headset and the HDMI
receiver are different rooms. The 7.1 sink stays on the card. After the
Index ELD appears, the wrapper opens that PCM beside it and plays the
same stream on both. On exit it removes that extra sink.

## Wendy Quest

AppID 3339970 ships as NW.js 0.48 (Chromium 85) for Windows. Proton
holds the prefix open for minutes, and Wine keeps the desk soundbar and
the Jabra in the playback device list next to the theater HDMI sink.
`scripts/wendy-quest.sh` ignores the Proton `%command%` and runs
NW.js 0.48.4 from `~/.local/share/nwjs/` against `package.nw`. It
re-applies the saved display profile's sink and exports that sink as
`PULSE_SINK` (soundbar on desk and workshare, GPU HDMI on theater).
The `rmmz-game` window rule keeps the window tiled. Saves stay in
`package.nw/save`.

```bash
~/.config/hypr/scripts/wendy-quest.sh %command%
```
