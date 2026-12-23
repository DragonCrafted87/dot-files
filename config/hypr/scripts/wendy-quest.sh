#!/usr/bin/env bash
# Native launcher for Wendy Quest. The Steam depot is an NW.js 0.48
# (Chromium 85) Windows build. Proton spends minutes in the prefix and
# Wine's audio device list keeps the desk soundbar and the Jabra next
# to the theater HDMI sink, so the game opens the wrong one.
#
# This script ignores the Proton command Steam appends and runs the
# matching Linux NW.js build against package.nw. At startup it applies
# the saved display profile's sink and exports that as PULSE_SINK.
# desk and workshare use the soundbar. theater uses the GPU HDMI sink.
# A profile change after the process is up does not move this stream.
#
# Steam launch options:
#   ~/.config/hypr/scripts/wendy-quest.sh %command%
set -euo pipefail

NW_VERSION="0.48.4"
NW_SHA256="49dbede465b5dc9a7e6cda244083e82ee59272be3a378951389ac0717e578f97"
APP_ID="3339970"
NW_ROOT="${XDG_DATA_HOME:-$HOME/.local/share}/nwjs"
NW_DIR="${NW_ROOT}/nwjs-v${NW_VERSION}-linux-x64"
NW_BIN="${NW_DIR}/nw"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/hypr"
LOG_FILE="${STATE_DIR}/wendy-quest.log"
PROFILE_FILE="${STATE_DIR}/display-profile"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUDIO_SH="${SCRIPT_DIR}/display-audio.sh"

log() {
    mkdir -p "$STATE_DIR" 2>/dev/null || true
    printf '%s %s\n' "$(date -Iseconds 2>/dev/null || date)" "$*" >>"$LOG_FILE" 2>/dev/null || true
}

current_profile() {
    if [[ -f "$PROFILE_FILE" ]]; then
        tr -d '[:space:]' <"$PROFILE_FILE"
    else
        printf '%s\n' ""
    fi
}

game_dir() {
    local override="${WENDY_QUEST_DIR:-}" lib path line
    if [[ -n "$override" && -f "$override/package.nw/package.json" ]]; then
        printf '%s\n' "$override"
        return 0
    fi
    local candidates=(
        "$HOME/games/steam-library/steamapps/common/Wendy Quest"
        "$HOME/.local/share/Steam/steamapps/common/Wendy Quest"
        "$HOME/.steam/steam/steamapps/common/Wendy Quest"
    )
    local vdf
    for vdf in \
        "$HOME/.local/share/Steam/steamapps/libraryfolders.vdf" \
        "$HOME/.steam/steam/steamapps/libraryfolders.vdf"
    do
        [[ -f "$vdf" ]] || continue
        while IFS= read -r line; do
            [[ "$line" == *'"path"'* ]] || continue
            path="${line#*\"path\"}"
            path="${path#*\"}"
            path="${path%%\"*}"
            [[ -n "$path" ]] || continue
            candidates+=("${path}/steamapps/common/Wendy Quest")
        done <"$vdf"
    done
    for lib in "${candidates[@]}"; do
        if [[ -f "$lib/package.nw/package.json" ]]; then
            printf '%s\n' "$lib"
            return 0
        fi
    done
    return 1
}

largest_monitor() {
    command -v hyprctl >/dev/null 2>&1 || return 1
    command -v python3 >/dev/null 2>&1 || return 1
    hyprctl monitors -j 2>/dev/null | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
except Exception:
    raise SystemExit(1)
best = None
best_area = -1
for m in data:
    if m.get("disabled") is True:
        continue
    w = int(m.get("width") or 0)
    h = int(m.get("height") or 0)
    area = w * h
    if w <= 0 or h <= 0 or area < best_area:
        continue
    best_area = area
    best = m
if not best:
    raise SystemExit(1)
print(best.get("name") or "")
print(int(best.get("width") or 0))
print(int(best.get("height") or 0))
print(int(best.get("x") or 0))
print(int(best.get("y") or 0))
'
}

pin_cursor() {
    local name="$1" w="$2" h="$3" x="$4" y="$5"
    command -v hyprctl >/dev/null 2>&1 || return 0
    [[ "$w" =~ ^[0-9]+$ && "$h" =~ ^[0-9]+$ ]] || return 0
    hyprctl dispatch movecursor "$((x + w / 2))" "$((y + h / 2))" >/dev/null 2>&1 || true
    log "cursor on ${name} ${w}x${h}"
}

pin_window() {
    local name="$1"
    command -v hyprctl >/dev/null 2>&1 || return 0
    command -v python3 >/dev/null 2>&1 || return 0
    (
        local n addr
        for n in $(seq 1 40); do
            sleep 0.25
            addr="$(hyprctl clients -j 2>/dev/null | python3 -c '
import json, sys
try:
    clients = json.load(sys.stdin)
except Exception:
    raise SystemExit(0)
for c in clients:
    title = str(c.get("title") or "")
    cls = str(c.get("class") or "")
    if cls == "rmmz-game":
        print(c.get("address") or "")
        break
' 2>/dev/null || true)"
            [[ -n "$addr" ]] || continue
            hyprctl dispatch focuswindow "address:${addr}" >/dev/null 2>&1 || true
            hyprctl dispatch movewindow "mon:${name}" >/dev/null 2>&1 || true
            log "moved ${addr} -> ${name}"
            break
        done
    ) &
}

ensure_nw() {
    if [[ -x "$NW_BIN" ]]; then
        return 0
    fi
    local url tmp archive
    url="https://dl.nwjs.io/v${NW_VERSION}/nwjs-v${NW_VERSION}-linux-x64.tar.gz"
    mkdir -p "$NW_ROOT"
    tmp="$(mktemp -d "${TMPDIR:-/tmp}/nwjs.XXXXXX")"
    archive="${tmp}/nwjs.tar.gz"
    log "download ${url}"
    curl -fL --retry 3 -o "$archive" "$url"
    echo "${NW_SHA256}  ${archive}" | sha256sum -c -
    tar -C "$NW_ROOT" -xzf "$archive"
    rm -rf "$tmp"
    [[ -x "$NW_BIN" ]]
}

pin_audio() {
    local profile sink
    profile="$(current_profile)"
    if [[ -x "$AUDIO_SH" && -n "$profile" ]]; then
        "$AUDIO_SH" "$profile" || true
    fi
    sink="$(pactl get-default-sink 2>/dev/null || true)"
    if [[ -n "$sink" ]]; then
        export PULSE_SINK="$sink"
        log "audio profile=${profile:-none} sink=${sink}"
    else
        log "audio profile=${profile:-none} sink=unset"
    fi
}

sanitize_launch_env() {
    local out="" part
    IFS=':' read -ra parts <<< "${LD_PRELOAD:-}" || true
    for part in "${parts[@]+"${parts[@]}"}"; do
        [[ -n "$part" ]] || continue
        [[ "$part" == *gameoverlayrenderer* ]] && continue
        [[ "$part" == *steamrt* ]] && continue
        out+="${out:+:}${part}"
    done
    if [[ -n "$out" ]]; then
        export LD_PRELOAD="$out"
    else
        unset LD_PRELOAD || true
    fi
    # Steam's runtime path overrides NW.js rpath and pulls in the wrong libs.
    unset LD_LIBRARY_PATH || true
}

cmd_status() {
    local dir profile sink mon
    dir="$(game_dir || true)"
    profile="$(current_profile)"
    sink="$(pactl get-default-sink 2>/dev/null || true)"
    printf 'game:     %s\n' "${dir:-missing}"
    printf 'nw:       %s\n' "$([[ -x "$NW_BIN" ]] && echo "$NW_BIN" || echo "missing v${NW_VERSION}")"
    printf 'profile:  %s\n' "${profile:-none}"
    printf 'sink:     %s\n' "${sink:-none}"
    if mon="$(largest_monitor || true)" && [[ -n "$mon" ]]; then
        printf 'output:   %s\n' "$(printf '%s\n' "$mon" | sed -n '1p')"
    fi
}

main() {
    local cmd="${1:-}" dir mon name w h x y
    case "$cmd" in
        status) cmd_status; return 0 ;;
        -h | --help | help)
            echo "Usage: wendy-quest.sh [status]"
            echo "Steam launch options: ~/.config/hypr/scripts/wendy-quest.sh %command%"
            return 0
            ;;
    esac

    dir="$(game_dir)" || {
        echo "Wendy Quest install not found" >&2
        log "game dir missing"
        return 1
    }
    ensure_nw
    pin_audio
    sanitize_launch_env
    if mon="$(largest_monitor || true)" && [[ -n "$mon" ]]; then
        name="$(printf '%s\n' "$mon" | sed -n '1p')"
        w="$(printf '%s\n' "$mon" | sed -n '2p')"
        h="$(printf '%s\n' "$mon" | sed -n '3p')"
        x="$(printf '%s\n' "$mon" | sed -n '4p')"
        y="$(printf '%s\n' "$mon" | sed -n '5p')"
        pin_cursor "$name" "$w" "$h" "$x" "$y"
        pin_window "$name"
    fi
    log "run nw=${NW_VERSION} dir=${dir} app=${STEAM_COMPAT_APP_ID:-${SteamAppId:-$APP_ID}} (proton args ignored)"
    cd "$dir"
    # package.json is the app. Saves stay in package.nw/save, which is
    # the directory Steam Cloud already syncs.
    exec "$NW_BIN" "${dir}/package.nw"
}

main "$@"
