#!/usr/bin/env bash
# Import compositor env into the user systemd, then start a bind unit so
# graphical-session.target can become active. ly -> Hyprland.desktop never
# reaches that target on its own (RefuseManualStart=yes).
set -euo pipefail

UNIT=hyprland-session.service
UNIT_DST="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/${UNIT}"
DOTFILES_ROOT_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/dot-files/root"

SET_VARS=()
SESSION_VARS=(
    DISPLAY
    WAYLAND_DISPLAY
    HYPRLAND_INSTANCE_SIGNATURE
    XDG_CURRENT_DESKTOP
    XDG_SESSION_TYPE
    XDG_SESSION_DESKTOP
    XDG_DATA_HOME
    XDG_CONFIG_HOME
    XDG_STATE_HOME
    XDG_CACHE_HOME
    PATH
    QT_QPA_PLATFORM
    QT_QPA_PLATFORMTHEME
    GDK_BACKEND
)

usage() {
    echo "Usage: graphical-session.sh start|stop|status|help" >&2
}

log() {
    printf 'graphical-session: %s\n' "$*"
}

set_vars() {
    local name
    SET_VARS=()
    for name in "${SESSION_VARS[@]}"; do
        if [[ -n "${!name:-}" ]]; then
            SET_VARS+=("$name")
        fi
    done
}

import_env() {
    set_vars
    if ((${#SET_VARS[@]} == 0)); then
        log "no session variables set to import"
        return 0
    fi
    # Prefix libxkbcommon must not leak into kitty/qs/Brave across linger.
    systemctl --user unset-environment LD_LIBRARY_PATH XDG_DATA_DIRS || true
    dbus-update-activation-environment --systemd "${SET_VARS[@]}"
    systemctl --user import-environment "${SET_VARS[@]}"
}

repo_root() {
    if [[ -n "${DOTFILES_ROOT:-}" ]]; then
        printf '%s\n' "$DOTFILES_ROOT"
        return 0
    fi
    if [[ -f "$DOTFILES_ROOT_FILE" ]]; then
        cat "$DOTFILES_ROOT_FILE"
    fi
}

ensure_unit() {
    local src root
    root="$(repo_root)"
    src="${root}/setup/files/hypr/${UNIT}"
    if [[ -n "$root" && -f "$src" ]]; then
        mkdir -p "$(dirname "$UNIT_DST")"
        if [[ ! -f "$UNIT_DST" ]] || ! cmp -s "$src" "$UNIT_DST"; then
            install -m 0644 "$src" "$UNIT_DST"
            systemctl --user daemon-reload
        fi
        return 0
    fi
    if [[ -f "$UNIT_DST" ]]; then
        return 0
    fi
    log "missing ${UNIT}; run update-role or copy setup/files/hypr/${UNIT}"
    return 1
}

ensure_dropins() {
    local root src dest unit reload=0
    root="$(repo_root)"
    [[ -n "$root" ]] || return 0
    shopt -s nullglob
    for src in "${root}/setup/files/hypr/"*.service.d/*.conf; do
        unit="$(basename "$(dirname "$src")")"
        unit="${unit%.d}"
        dest="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/${unit}.d/$(basename "$src")"
        mkdir -p "$(dirname "$dest")"
        if [[ ! -f "$dest" ]] || ! cmp -s "$src" "$dest"; then
            install -m 0644 "$src" "$dest"
            reload=1
        fi
    done
    shopt -u nullglob
    if [[ "$reload" == "1" ]]; then
        systemctl --user daemon-reload
    fi
}

cmd_start() {
    import_env
    ensure_unit
    ensure_dropins
    # Weekly timer owns the rewrite. This covers a machine that was off.
    if [[ -f "${HOME}/.config/hypr/scripts/hyprsunset-times.py" ]]; then
        python3 "${HOME}/.config/hypr/scripts/hyprsunset-times.py" refresh || true
    fi
    # An old qs-startmenu enable would start with the session target.
    # Disable it before that target comes up. hyprdesk itself starts
    # from the unit After= relationship, not from a parallel start here.
    if [[ -x /usr/local/bin/hyprdesk ]]; then
        systemctl --user disable --now qs-startmenu.service >/dev/null 2>&1 || true
        systemctl --user enable hyprdesk.service >/dev/null 2>&1 || true
    fi
    if systemctl --user is-active --quiet "$UNIT"; then
        # Linger can leave the bind up after a crash without exec-shutdown.
        # Restart so WantedBy=graphical-session.target units run again.
        log "restarting ${UNIT} for this compositor"
        systemctl --user restart "$UNIT"
    else
        systemctl --user start "$UNIT"
        log "started ${UNIT}"
    fi
    # Source install can leave these disabled if the role rebooted before
    # enable-session-units. Start them once the session target is up.
    systemctl --user start hypridle.service hyprpolkitagent.service || true
    # The desktop portal is often socket-activated before WAYLAND_DISPLAY
    # is imported. It then never binds ScreenCast, and Discord's share
    # picker does not open. Start the Hyprland backend, then restart the
    # frontend so it looks the backend up again.
    systemctl --user start xdg-desktop-portal-hyprland.service || true
    systemctl --user restart xdg-desktop-portal.service || true
    if [[ -x "${HOME}/.config/hypr/scripts/idle-display-watch.sh" ]]; then
        "${HOME}/.config/hypr/scripts/idle-display-watch.sh" ensure || true
    fi
    boinc_gpu_at_login
}

boinc_gpu_bin() {
    local root cmd
    if [[ -x /usr/local/bin/boinc-gpu ]]; then
        printf '%s\n' /usr/local/bin/boinc-gpu
        return 0
    fi
    root="$(repo_root)"
    cmd="${root}/setup/files/boinc/boinc-gpu.sh"
    if [[ -n "$root" && -x "$cmd" ]]; then
        printf '%s\n' "$cmd"
        return 0
    fi
    cmd="${HOME}/dot-files/setup/files/boinc/boinc-gpu.sh"
    if [[ -x "$cmd" ]]; then
        printf '%s\n' "$cmd"
        return 0
    fi
    return 1
}

# Login means the desk is in use. Retry because the client may still be
# opening its RPC port. Logout is the idle case and turns the GPU back on.
boinc_gpu_at_login() {
    local bin
    bin="$(boinc_gpu_bin)" || return 0
    systemd-run --user --collect --quiet \
        /bin/bash -c "bin=$(printf '%q' "$bin"); for _ in 1 2 3 4 5 6 7 8 9 10 11 12; do \"\$bin\" active && exit 0; sleep 5; done" \
        >/dev/null 2>&1 || true
}

cmd_stop() {
    local bin
    # The seat is going away. BOINC keeps running under linger, and the
    # GPU should follow the dark displays.
    if bin="$(boinc_gpu_bin)"; then
        "$bin" idle >/dev/null 2>&1 || true
    fi
    if [[ -x "${HOME}/.config/hypr/scripts/idle-display-watch.sh" ]]; then
        "${HOME}/.config/hypr/scripts/idle-display-watch.sh" stop || true
    fi
    if ! systemctl --user is-active --quiet "$UNIT"; then
        return 0
    fi
    systemctl --user stop "$UNIT"
    log "stopped ${UNIT}"
}

cmd_status() {
    local unit
    for unit in graphical-session.target "$UNIT" network-mounts.service hypridle.service hyprpolkitagent.service mako.service; do
        printf '%s %s\n' "$unit" "$(systemctl --user is-active "$unit" || true)"
    done
}

cmd="${1:-}"
case "$cmd" in
    start) cmd_start ;;
    stop) cmd_stop ;;
    status) cmd_status ;;
    -h | --help | help) usage ;;
    "")
        usage
        exit 1
        ;;
    *)
        usage
        exit 1
        ;;
esac
