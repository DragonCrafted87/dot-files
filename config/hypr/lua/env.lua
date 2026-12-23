hl.env("XCURSOR_SIZE", "24")
hl.env("HYPRCURSOR_SIZE", "24")
hl.env("XCURSOR_THEME", "breeze_cursors")
hl.env("HYPRCURSOR_THEME", "breeze_cursors")

hl.env("XDG_DATA_HOME", "/home/dragon/.local/share")
hl.env("XDG_CONFIG_HOME", "/home/dragon/.config")
hl.env("XDG_STATE_HOME", "/home/dragon/.local/state")
hl.env("XDG_CACHE_HOME", "/home/dragon/.cache")

hl.env("XDG_CURRENT_DESKTOP", "Hyprland:KDE")
hl.env("XDG_SESSION_TYPE", "wayland")
hl.env("XDG_SESSION_DESKTOP", "Hyprland")
hl.env("QT_QPA_PLATFORM", "wayland")
hl.env("QT_QPA_PLATFORMTHEME", "kde")
hl.env("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
hl.env("GDK_BACKEND", "wayland,x11")
hl.env("GTK_THEME", "Adwaita:dark")
hl.env("TERMINAL", "kitty")

hl.env("SAL_USE_VCLPLUGIN", "kf6")
hl.env("SSH_ASKPASS_REQUIRE", "never")

local function this_host()
    local fh = io.open("/etc/hostname", "r")
    if not fh then
        return ""
    end
    local name = fh:read("*l") or ""
    fh:close()
    return name
end

local function drm_card(pci_device)
    for i = 0, 8 do
        local fh = io.open("/sys/class/drm/card" .. i .. "/device/device", "r")
        if fh then
            local id = (fh:read("*l") or ""):lower()
            fh:close()
            if id == pci_device then
                return "/dev/dri/card" .. i
            end
        end
    end
    return nil
end

-- The desktop stays on the 7900 (0x744c). The motherboard GPU is
-- left out of a new session so it can be passed to a VM.
-- by-path names contain colons, which AQ_DRM_DEVICES uses as separators.
-- Aquamarine reads these when the DRM backend starts, after this file.
if this_host():match("^runewyrm") then
    local dgpu = drm_card("0x744c")
    if dgpu then
        hl.env("AQ_DRM_DEVICES", dgpu)
    end
    hl.env("AQ_MGPU_NO_EXPLICIT", "1")
    hl.env("AQ_FORCE_LINEAR_BLIT", "1")
end
