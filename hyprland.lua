-- Hyprland for the 16-inch MacBook Pro (M4 Pro) on Aurora NixOS.
--
-- Every choice comes from settings.json, through `aurora-desktop`, which
-- writes ~/.local/state/aurora/settings.lua each time this file loads. So
-- `aurora-desktop refresh` (or a switch in Settings) changes things live,
-- with no rebuild. desktop.nix puts `aurora_desktop`, `aurora_fallback` and
-- `hyprbars_plugin` above this file.
--
-- Hyprland 0.57 reads Lua: https://wiki.hypr.land/configuring/
-- Super is the Command (⌘) key.

local state = os.getenv("HOME") .. "/.local/state/aurora"
os.execute(aurora_desktop .. " generate hyprland >/dev/null 2>&1")
local loaded, aurora = pcall(dofile, state .. "/settings.lua")
if not loaded or type(aurora) ~= "table" then
    aurora = dofile(aurora_fallback) -- the defaults, if settings.json is broken
end

local S, theme, D = aurora.settings, aurora.theme, aurora.derived

-- A plugin that crashed Hyprland is skipped until it is rebuilt
-- (aurora/crashguard.py). The desktop starts without that feature instead.
local function load_plugin(path)
    if path == "" then return end
    for _, bad in ipairs(D.quarantine or {}) do
        if bad == path then return end
    end
    pcall(hl.plugin.load, path)
end

local terminal = "foot"
local launchpad = "aurora-launchpad"
local browser  = "google-chrome-stable"
local files    = "nautilus --new-window"
local lock     = "aurora-desktop lock"


------------------
---- DISPLAYS ----
------------------

-- The built-in screen shows the whole 3456x2234 panel, notch included. The
-- top bar is exactly as tall as the notch strip, so windows start below the
-- camera, like the macOS menu bar.
--
-- Adaptive refresh (ProMotion): the panel runs anywhere from 24 to 120 Hz,
-- slowing down when nothing moves. 1 always, 2 only for full-screen apps,
-- 0 off. Settings → Displays.
hl.monitor({
    output   = D.panel or "eDP-1",
    mode     = "preferred",
    position = "0x0",
    scale    = tostring(S.display.scale),
    cm       = S.display.colorProfile,
    vrr      = tonumber(S.display.panelVrr) or 0,
})

-- Screens arranged in Settings → Displays, by name (such as "DP-1").
for _, m in ipairs(D.external_monitors) do
    hl.monitor(m)
end

-- Any other display: its best mode, placed automatically, without
-- adaptive refresh (some external screens flicker with it).
hl.monitor({
    output   = "",
    mode     = "preferred",
    position = "auto",
    scale    = "auto",
    vrr      = 0,
})


-------------------
---- AUTOSTART ----
-------------------

-- Hyprland draws the pointer itself, and has to be told which cursor to
-- use; otherwise it falls back to its own blue placeholder.
local function set_cursor()
    hl.exec_cmd("hyprctl setcursor " .. theme.cursor .. " " .. theme.cursor_size)
end

-- The bar, Dock, wallpaper, notifications and screen lock all start from
-- settings.json; anything turned off there doesn't start. Control Center
-- starts with them, as the notifications part.
hl.on("hyprland.start", function ()
    set_cursor()
    hl.exec_cmd(aurora_desktop .. " session")
end)
hl.on("config.reloaded", set_cursor)


-------------------------------
---- ENVIRONMENT VARIABLES ----
-------------------------------

-- The Mac's own black arrow, the same in every app.
hl.env("XCURSOR_THEME", theme.cursor)
hl.env("XCURSOR_SIZE", tostring(theme.cursor_size))
hl.env("HYPRCURSOR_SIZE", tostring(theme.cursor_size))

-- Started from a text login, the session type would read "tty", and Chrome/Electron
-- apps launched with --ozone-platform-hint=auto would fall back to blurry XWayland.
hl.env("XDG_SESSION_TYPE", "wayland")
hl.env("XDG_CURRENT_DESKTOP", "Hyprland")


-----------------------
---- LOOK AND FEEL ----
-----------------------

-- Colours, rounding and fonts are the same ones the top bar, Dock and apps use.
hl.config({
    -- HDR videos and games switch the screen to HDR while they're full screen.
    render = { cm_auto_hdr = S.display.autoHdr == false and 0 or 1 },
    general = {
        gaps_workspaces = S.motion.petalRing and 0 or 5,
        gaps_in     = D.gaps_in,
        gaps_out    = D.gaps_out,
        -- The outline: Settings → Appearance → Colours (the accent unless
        -- you pick your own; two colours make a gradient).
        border_size = D.outline_width,
        col = {
            active_border   = D.outline_gradient
                and { colors = { theme.outline, theme.outlineEnd }, angle = 45 }
                or theme.outline,
            -- Windows behind keep a hairline (design: line-strong), never white.
            inactive_border = theme.hairline,
        },
        resize_on_border = true,
        extend_border_grab_area = 9,
        allow_tearing    = false,
        layout           = "dwindle",
    },

    decoration = {
        rounding       = theme.radius,
        rounding_power = 2,
        -- Late sun: light from the upper right, so the shadow falls long
        -- to the lower left. Windows behind get a lighter one, so the
        -- front window stands out (design: shadow-window / -back).
        shadow = {
            enabled        = S.appearance.shadows,
            range          = 46,
            offset         = { -10, 22 },
            render_power   = 3,
            color          = 0x33281604,
            color_inactive = 0x1a281604,
        },
        -- Blur stays cheap: two passes, only behind see-through things. A
        -- little vibrancy keeps the wallpaper's colour in the frost, like the
        -- design's blur(16px) saturate(1.3).
        blur = {
            enabled   = S.appearance.blur,
            size      = 8,
            passes    = 2,
            vibrancy  = 0.2,
            new_optimizations = true,
        },
    },

    cursor = {
        -- Draw the pointer in software. The Mac's hardware cursor lags behind
        -- and drifts away from where clicks land.
        no_hardware_cursors = true,
        -- The pointer stays where you left it when a window is brought
        -- forward (Dock, ⌘Tab), as on macOS.
        no_warps = true,
    },

    animations = {
        enabled = S.motion.enabled,
    },

    dwindle = {
        preserve_split = true,
    },

    misc = {
        force_default_wallpaper = 0,
        disable_hyprland_logo   = true,
        background_color        = theme.base,
        focus_on_activate       = true, -- an app asking for attention comes forward
        -- If the lock screen ever stops, `aurora-desktop lock` can lock again
        -- instead of leaving a red "lock screen crashed" screen.
        allow_session_lock_restore = true,
        -- Adaptive refresh, again: Hyprland only applies a screen's own vrr
        -- (above) when this changes, so it follows the built-in screen's
        -- choice. External screens keep their own vrr = 0.
        vrr = tonumber(S.display.panelVrr) or 0,
    },
})


----------------
---- MOTION ----
----------------

-- Things move on springs, so they speed up and settle naturally instead of
-- following a fixed timer. Kept few and light.
--
-- `spring`: pop-ups and panels opening. Slightly under-damped, so they land
--           with the smallest settle.
-- `land`:   windows opening, moving and resizing. The same speed, critically
--           damped: text that overshoots is hard to read (design: Motion).
-- `glide`:  desktops sliding sideways, critically damped (no bounce), like a
--           three-finger swipe on a Mac.
-- `out`:    fades and colour changes, a quick start that eases off.
hl.curve("spring", { type = "spring", mass = 1, stiffness = 280, damping = 27 })
hl.curve("land",   { type = "spring", mass = 1, stiffness = 280, damping = 2*math.sqrt(280) })
hl.curve("ring",   { type = "spring", mass = 1, stiffness = (2*math.pi/0.50)^2, damping = 4*math.pi/0.50 })
hl.curve("glide",  { type = "spring", mass = 1, stiffness = 210, damping = 29 })
hl.curve("out",    { type = "bezier", points = { {0.22, 1}, {0.36, 1} } })
hl.curve("linear", { type = "bezier", points = { {0, 0}, {1, 1} } })

-- Settings → Animations → Speed scales every duration.
local function anim(leaf, speed, curve, style)
    local spec = { leaf = leaf, enabled = true, speed = speed * D.motion_scale, style = style }
    if curve == "out" or curve == "linear" then spec.bezier = curve else spec.spring = curve end
    hl.animation(spec)
end

anim("global",           6,   "out")
anim("windows",          5,   "land")
anim("windowsIn",        S.motion.petalRing and (5.1 / (S.motion.petalSpeed or 1)) or 4.5, S.motion.petalRing and "out" or "land", "popin 92%")
-- Closing only fades, without shrinking: a closing window stops updating
-- its outline and title bar, so if it shrank they'd linger at full size
-- after the window had gone. Fading keeps the three as one piece.
anim("windowsOut",       2.5, "out",    "popin 100%")
anim("border",           4,   "out")
hl.animation({ leaf = "borderangle", enabled = false })
anim("fade",             3,   "out")
anim("layersIn",         3.5, "spring", "popin 96%")
anim("layersOut",        2,   "out",    "fade")
anim("workspaces",       S.motion.petalRing and (5 / (S.motion.ringSpeed or 0.6)) or 5, S.motion.petalRing and "ring" or "glide", "slide")
anim("specialWorkspace", 4,   "land",   "slidevert")


--------------------
---- TITLE BARS ----
--------------------

-- Use the same decoration policy in both layouts. App-owned headers
-- stay in charge of their own buttons, including frameless Electron apps.
-- A NixOS switch changes store paths while the compositor still owns live
-- decorations and callbacks. Hyprland compares plugin paths literally and
-- would unload/reinitialize them on reload. Keep this process's mappings
-- until logout, even on the first upgrade from an older configuration.
local function session_plugins()
    local mapped = {}
    local maps = io.open("/proc/self/maps", "r")
    if not maps then return mapped end
    for line in maps:lines() do
        local path, name = line:match("%s(/nix/store/[^/ ]+/lib/(lib[%w_]+%.so))$")
        if name then mapped[name] = path end
    end
    maps:close()
    return mapped
end
local mapped = session_plugins()
workspace_plugin = mapped["libpoppy_workspaces.so"] or workspace_plugin
overview_plugin = mapped["libpoppy_overview.so"] or overview_plugin
hyprbars_plugin = mapped["libhyprbars.so"] or hyprbars_plugin

load_plugin(workspace_plugin)
if hl.plugin.poppy and hl.plugin.poppy.wallpaper_motion then
    local intensity = ({quiet = 0.4, gentle = 0.7, lively = 1.0})[S.motion.intensity] or 1.0
    hl.plugin.poppy.wallpaper_motion(S.motion.enabled and S.motion.wallpaper == true,
        S.motion.enabled and S.motion.petalRing == true, S.dock, D.motion_scale / (S.motion.petalSpeed or 1),
        intensity, S.motion.ringStrength or 1, S.motion.petalStrength or 1.8)
end
-- The overview (three fingers up, or F3) is drawn by Hyprland itself, so it
-- follows the fingers. Without the plugin the GTK one opens instead.
load_plugin(overview_plugin)
local overview = hl.plugin.poppy_overview
if overview then
    overview.setup({
        motion = S.motion.enabled, time_scale = D.motion_scale,
        accent = theme.accent, base = theme.base, text = theme.text, font = theme.font,
    })
end
load_plugin(hyprbars_plugin)
local has_bars = hl.plugin.hyprbars ~= nil -- false if the plugin couldn't load

local zoom = aurora_desktop .. " window zoom"

if has_bars then
hl.config({
    plugin = {
        hyprbars = {
            enabled               = S.windows.titleBars,
            bar_height            = theme.titleHeight or 22,
            -- The window's own paper unless the owner picked a colour. The
            -- design has no title strip, so this one is slim and wordless:
            -- just the three buttons.
            bar_color             = theme.titleBar,
            bar_title_enabled     = false,
            ["col.text"]          = theme.titleBarText,
            bar_text_font         = theme.font,
            bar_text_size         = 11,
            bar_text_weight       = "medium",
            bar_buttons_alignment = "left",
            bar_padding           = theme.space.md,
            bar_button_padding    = theme.space.sm,
            bar_part_of_window    = true,
            bar_precedence_over_border = true,
            -- Symbols always show, so it's clear what each button does.
            -- They are on every window: in colour in front, gray behind.
            icon_on_hover         = false,
            buttons_on_hover      = false,
            inactive_button_color = theme.buttonIdle,
            on_double_click       = zoom,
        },
    },
})

-- Poppy red-orange (close), poppy gold (minimize), lupine (zoom), left to right.
local function button(color, symbol_color, icon, action)
    hl.plugin.hyprbars.add_button({
        bg_color = color,
        fg_color = symbol_color,
        size     = theme.space.md, -- 12 px, as in our apps (design: Window)
        icon     = icon,
        action   = action,
    })
end
button(theme.close,    theme.buttonGlyph, "×", aurora_desktop .. " window close")
button(theme.minimize, theme.buttonGlyph, "−", aurora_desktop .. " window minimize")
button(theme.zoom,     theme.buttonGlyph, "+", zoom)
end


---------------
---- INPUT ----
---------------

hl.config({
    input = {
        kb_layout    = S.input.keyboardLayout,
        -- 1: the window under the pointer becomes active; 0: only on click.
        follow_mouse = S.windows.focusFollowsMouse and 1 or 0,
        sensitivity  = S.input.pointerSpeed,
        -- "adaptive": faster moves go further, as on macOS; "flat": they don't.
        accel_profile = S.input.acceleration == "flat" and "flat" or "adaptive",
        touchpad = {
            natural_scroll       = S.input.naturalScroll,
            tap_to_click         = S.input.tapToClick,
            clickfinger_behavior = true, -- two-finger click = right click, as on macOS
            disable_while_typing = true,
            scroll_factor        = S.input.poppyTrackpad and 0.45 or math.max(0.25, math.min(2, tonumber(S.input.scrollSpeed) or 1)),
        },
    },
    -- Keep swiping to pass more than one desktop.
    gestures = {
        workspace_swipe_forever = S.input.continuousSwipe == true,
    },
})

if S.input.poppyTrackpad then
    hl.config({ gestures = {
        workspace_swipe_distance = 420, workspace_swipe_cancel_ratio = 0.35,
        workspace_swipe_min_speed_to_force = 18, workspace_swipe_create_new = false,
    } })
end

-- Empty desktops must exist before a gesture can interpolate to them.
for i = 1, 3 do
    hl.workspace_rule({ workspace = tostring(i), persistent = true })
end

-- Three-finger swipe left and right switches desktops; the desktop follows
-- your fingers and glides the rest of the way.
if S.input.threeFingerSwipe then
    hl.gesture({
        fingers   = 3,
        direction = "horizontal",
        action    = "workspace",
    })
    local travel = 0
    hl.gesture({
        fingers = 3, direction = "vertical",
        action = overview and {
            start  = function() overview.begin() end,
            update = function(e) overview.update(e.delta.y, e.time_ms) end,
            finish = function(e) overview.finish(e.cancelled, e.time_ms) end,
        } or {
            start = function(e) travel = e.delta.y end,
            update = function(e) travel = travel + e.delta.y end,
            finish = function(e)
                if not e.cancelled and math.abs(travel) >= 50 then
                    hl.exec_cmd(travel < 0 and "aurora-overview --show" or "aurora-overview --dismiss")
                end
                travel = 0
            end,
        },
    })
end


---------------------
---- KEYBINDINGS ----
---------------------

-- Laid out like macOS (⌘ is Super, ⌥ is Alt, ⌃ is Ctrl). Linux apps expect
-- Ctrl where Mac apps expect ⌘, so ⌘ + a key reaches the app as Ctrl + that
-- key (⌘C copies, ⌘T opens a tab), and the Mac's text keys are turned into
-- Linux's (⌥← jumps a word, ⌘← goes to the start of the line). Desktops
-- moved to ⌃, as on the Mac, so ⌘ + a number reaches the app (Chrome tabs).

local mod = "SUPER"
-- Window style: overlapping (every window floats, like macOS) or tiled.
local overlapping = S.windows.style ~= "tiled"
local send = hl.dsp.send_shortcut
local function active() return hl.get_active_window() end

-- Terminals use Ctrl + C to stop a program, so they get Ctrl + Shift instead.
local terminals = { foot = true }
-- Our own apps don't know Ctrl + W, so ⌘W closes their window directly.
local function closes_directly(w)
    return terminals[w.class] or w.class:find("^dev%.aurora%.") ~= nil
end
local function in_terminal()
    local w = active()
    return w ~= nil and terminals[w.class] == true
end

-- The Claude app has a terminal inside it, where Ctrl + C stops a program
-- instead of copying. In that app ⌘C ⌘V ⌘X send the old Copy, Paste and Cut
-- keys (Ctrl + Insert, Shift + Insert, Shift + Delete): its terminal leaves
-- them to the app, and its chat box copies and pastes with them too.
local insert_keys = { ["com.anthropic.Claude"] = true }
local edit_keys = { c = { "CTRL", "Insert" }, v = { "SHIFT", "Insert" }, x = { "SHIFT", "Delete" } }

-- ⌘ + key in an app → `mods` + `key` (`term` instead in a terminal; `edit`,
-- a { mods, key } pair, instead in the apps listed in insert_keys).
local function app_key(keys, mods, key, term, edit)
    hl.bind(keys, function()
        local m, k = mods, key
        local w = active()
        if w and w.class == "chatgpt" and key == "n" and mods == "CTRL" then
            m = "CTRL + ALT + SHIFT" -- Electron File > New Window
        elseif term and w and terminals[w.class] then
            m = term
        elseif edit and w and insert_keys[w.class] then
            m, k = edit[1], edit[2]
        end
        hl.dispatch(send({ mods = m, key = k }))
    end, { repeating = true })
end

-- Every app's own ⌘ shortcuts: ⌘C ⌘V ⌘X ⌘A ⌘S ⌘F ⌘T ⌘N ⌘R ⌘L ⌘P ⌘O…,
-- and with ⇧ (⇧⌘T reopens a tab, ⇧⌘Z redoes). ⌘F ⌘K ⌘H ⌘M ⌘Q ⌘W are below.
for key in ("abcdegijlnoprstuvxy"):gmatch(".") do
    app_key(mod .. " + " .. key, "CTRL", key, "CTRL + SHIFT", edit_keys[key])
    app_key(mod .. " + SHIFT + " .. key, "CTRL + SHIFT", key)
end
-- ⌘Z undoes: Ctrl + Z in apps; in a terminal Ctrl + / (sent as Ctrl + _,
-- the shell's and Claude Code's undo), since Ctrl + Z there pauses a program.
hl.bind(mod .. " + z", function()
    if in_terminal() then hl.dispatch(send({ mods = "CTRL", key = "slash" }))
    else hl.dispatch(send({ mods = "CTRL", key = "z" })) end
end, { repeating = true })
app_key(mod .. " + SHIFT + z", "CTRL + SHIFT", "z")
for key in ("fkw"):gmatch(".") do app_key(mod .. " + SHIFT + " .. key, "CTRL + SHIFT", key) end
-- ⌘K clears the terminal (Ctrl + L); ⌘F searches it (foot's Ctrl + Shift + R).
hl.bind(mod .. " + k", function()
    if in_terminal() then hl.dispatch(send({ mods = "CTRL", key = "l" }))
    else hl.dispatch(send({ mods = "CTRL", key = "k" })) end
end)
hl.bind(mod .. " + f", function()
    if in_terminal() then hl.dispatch(send({ mods = "CTRL + SHIFT", key = "r" }))
    else hl.dispatch(send({ mods = "CTRL", key = "f" })) end
end)
-- ⌘1…⌘9 pick a tab; ⌘+ ⌘- ⌘0 zoom; ⌘/ and ⌘Return as in the app.
for i = 0, 9 do app_key(mod .. " + " .. i, "CTRL", tostring(i)) end
app_key(mod .. " + equal",  "CTRL", "equal")
app_key(mod .. " + minus",  "CTRL", "minus")
app_key(mod .. " + slash",  "CTRL", "slash")
app_key(mod .. " + Return", "CTRL", "Return")
-- ⌘[ ⌘] back and forward; ⇧⌘[ ⇧⌘] and ⌥⌘← ⌥⌘→ the previous and next tab.
app_key(mod .. " + bracketleft",  "ALT", "Left")
app_key(mod .. " + bracketright", "ALT", "Right")
app_key(mod .. " + SHIFT + bracketleft",  "CTRL", "Page_Up")
app_key(mod .. " + SHIFT + bracketright", "CTRL", "Page_Down")
app_key(mod .. " + ALT + left",  "CTRL", "Page_Up")
app_key(mod .. " + ALT + right", "CTRL", "Page_Down")

-- Moving in text: ⌘← ⌘→ start and end of the line, ⌘↑ ⌘↓ of the document,
-- ⌥← ⌥→ a word at a time; add ⇧ to select. ⌥⌫ deletes a word, ⌘⌫ the line.
for _, sel in ipairs({ "", "SHIFT" }) do
    local plus = sel == "" and "" or " + " .. sel
    local with = sel == "" and "" or sel .. " + "
    app_key(mod .. plus .. " + left",  sel, "Home")
    app_key(mod .. plus .. " + right", sel, "End")
    app_key(mod .. plus .. " + up",    with .. "CTRL", "Home")
    app_key(mod .. plus .. " + down",  with .. "CTRL", "End")
    app_key("ALT" .. plus .. " + left",  with .. "CTRL", "Left")
    app_key("ALT" .. plus .. " + right", with .. "CTRL", "Right")
end
app_key("ALT + BackSpace", "CTRL", "BackSpace")
hl.bind(mod .. " + BackSpace", function()
    if in_terminal() then
        hl.dispatch(send({ mods = "CTRL", key = "u" }))
    else
        hl.dispatch(send({ mods = "SHIFT", key = "Home" }))
        hl.dispatch(send({ mods = "", key = "BackSpace" }))
    end
end, { repeating = true })

-- Windows and apps.
-- ⌘W closes the tab or window; ⌘Q quits the app (held: force quits it);
-- ⌘H hides the app and ⌥⌘H the others; ⌘M minimizes; ⌃⌘F zooms;
-- ⌥⌘Esc opens Force Quit Applications.
local function json_str(s)
    local v = tostring(s or ""):gsub("%c", " "):gsub("\\", "\\\\"):gsub('"', '\\"')
    return '"' .. v .. '"'
end
local function hud_ipc(payload)
    local escaped = payload:gsub("'", "'\\''")
    hl.exec_cmd("busctl --user --auto-start=no call dev.aurora.ControlCenter /dev/aurora/ControlCenter"
        .. " org.freedesktop.Application ActivateAction 'sava{sv}' hud 1 s '" .. escaped .. "' 0")
end
local function each(windows, fn)
    for _, w in ipairs(windows) do
        if w.mapped and not (w.workspace and w.workspace.special) then fn(w) end
    end
end
local function hide(w)
    hl.dispatch(hl.dsp.window.move({ workspace = "special:minimized", window = "address:" .. w.address, follow = false }))
end
hl.bind(mod .. " + w", function()
    local w = active()
    if not w then return end
    if closes_directly(w) then hl.dispatch(hl.dsp.window.close())
    else hl.dispatch(send({ mods = "CTRL", key = "w" })) end
end)

-- ⌘Q asks every window of the app to close. Still holding it 0.85 s later
-- force quits the ones that stayed open (a "save changes?" box, a frozen app);
-- letting go of Q or ⌘ cancels that. The timing and the force quit happen here:
-- the Control Center only draws the countdown card.
local quitting, switching = nil, nil
local cmdq_seq = os.time() * 10000
local switcher_seq = os.time() * 10000

local function release_quit()
    local press = quitting
    quitting = nil
    if press and press.card then
        hud_ipc('{"op":"cmdq_release","seq":' .. press.seq .. '}')
    end
end
-- Asked again before acting: the release bind doesn't fire when ⌘ is let go
-- before Q, and nothing may be force quit unless both are still down.
local function quit_keys_held()
    return hl.is_key_down("q") and (hl.is_key_down("Super_L") or hl.is_key_down("Super_R"))
end
-- Only the windows that were there when ⌘Q was pressed.
local function still_open(press)
    local open = {}
    for _, w in ipairs(press.windows) do
        if w.mapped and w.class == press.class and (w.pid or 0) > 1 then
            table.insert(open, w)
        end
    end
    return open
end
hl.bind(mod .. " + q", function()
    if quitting then return end
    local w = active()
    if switching and switching.apps[switching.at] then
        w = switching.apps[switching.at].window
    end
    if not w or not w.mapped then return end
    cmdq_seq = cmdq_seq + 1
    local press = { seq = cmdq_seq, class = w.class, pid = w.pid, windows = { w } }
    -- A window with no class can't be matched to others: only that one.
    if w.class and w.class ~= "" then press.windows = hl.get_windows({ class = w.class }) end
    quitting = press
    -- Codex keeps background work alive when the last window closes.
    -- Hold for the application's Quit command, respecting save prompts.
    if w.class == "chatgpt" then
        local address, from_switcher = w.address, switching
        press.card = true
        hud_ipc('{"op":"cmdq_press","seq":' .. press.seq .. ',"class":"chatgpt","graceful":true}')
        hl.timer(function()
            if quitting ~= press then return end
            local current = active()
            if from_switcher and switching == from_switcher and switching.apps[switching.at] then
                current = switching.apps[switching.at].window
            end
            if quit_keys_held() and current and current.mapped and current.address == address
                and current.class == press.class and current.pid == press.pid then
                hl.dispatch(send({ mods = "CTRL", key = "q", window = "address:" .. address }))
            end
            release_quit()
        end, { type = "oneshot", timeout = 670 })
        return
    end
    for _, o in ipairs(press.windows) do
        if o.mapped then hl.dispatch(hl.dsp.window.close({ window = "address:" .. o.address })) end
    end
    hl.timer(function()
        if quitting ~= press or not quit_keys_held() or #still_open(press) == 0 then return end
        press.card = true
        hud_ipc('{"op":"cmdq_press","seq":' .. press.seq .. ',"class":' .. json_str(press.class) .. '}')
    end, { type = "oneshot", timeout = 180 })
    hl.timer(function()
        if quitting ~= press then return end
        if not quit_keys_held() then release_quit() return end
        for _, o in ipairs(still_open(press)) do
            hl.dispatch(hl.dsp.window.kill({ window = "address:" .. o.address }))
        end
        release_quit()
    end, { type = "oneshot", timeout = 850 })
end)
hl.bind("q", release_quit, { release = true, non_consuming = true, ignore_mods = true, transparent = true })

hl.bind(mod .. " + h", function()
    local w = active()
    if w and w.class and w.class ~= "" then each(hl.get_windows({ class = w.class }), hide)
    elseif w then hide(w) end
end)
hl.bind(mod .. " + ALT + h", function()
    local w = active()
    if not w or not w.workspace then return end
    each(hl.get_workspace_windows(w.workspace.id), function(o)
        if o.class ~= w.class then hide(o) end
    end)
end)
local function window_key(keys, action)
    hl.bind(keys, function()
        local w = active()
        if w then hl.exec_cmd("aurora-desktop window " .. action .. " " .. w.address) end
    end)
end
hl.bind(mod .. " + m", function() -- here, not through a command: nothing to wait for
    local w = active()
    if w and w.mapped and not (w.workspace and w.workspace.special) then hide(w) end
end)
hl.bind(mod .. " + CTRL + f", hl.dsp.exec_cmd("aurora-desktop window zoom"))
window_key("CTRL + ALT + c", "center")
hl.bind(mod .. " + ALT + Escape", hl.dsp.exec_cmd("aurora-desktop force-quit"))

-- ⌘Tab: previews an icon row when held past 90 ms; quick tap switches directly.
-- Does not drag minimized apps out of the Dock while stepping through choices.
local function focus_rank(w)
    local rank = w.focus_history_id or -1
    return rank < 0 and math.huge or rank
end
local function app_order()
    local seen, apps, windows = {}, {}, {}
    local current = active()
    for _, w in ipairs(hl.get_windows()) do
        if w.mapped and w.class and w.class ~= "" and w.workspace
           and (not w.workspace.special or w.workspace.name == "special:minimized")
           and w.class ~= "dev.aurora.ControlCenter" and w.class ~= "dev.aurora.Launchpad" then
            table.insert(windows, w)
        end
    end
    table.sort(windows, function(a, b)
        if (a == current) ~= (b == current) then return a == current end
        if a.workspace.special ~= b.workspace.special then return not a.workspace.special end
        if focus_rank(a) == focus_rank(b) then return a.address < b.address end
        return focus_rank(a) < focus_rank(b)
    end)
    for _, w in ipairs(windows) do
        if not seen[w.class] then
            seen[w.class] = true
            table.insert(apps, { window = w, address = w.address, class = w.class })
        end
    end
    return apps
end
local function show_switcher()
    local items = {}
    for _, item in ipairs(switching.apps) do
        table.insert(items, '{"class":' .. json_str(item.class) .. ',"address":' .. json_str(item.address) .. '}')
    end
    switcher_seq = switcher_seq + 1
    switching.shown = true
    hud_ipc('{"op":"switcher_show","seq":' .. switcher_seq
        .. ',"selected":' .. json_str(switching.apps[switching.at].address)
        .. ',"items":[' .. table.concat(items, ",") .. ']}')
end
local function switch_app(step)
    if not switching then
        local apps = app_order()
        if #apps == 0 then return end
        local start = apps[1].window == active() and 1 or (step > 0 and 0 or 1)
        switching = { apps = apps, at = start }
        local session = switching
        hl.timer(function()
            if switching == session and not session.shown then show_switcher() end
        end, { type = "oneshot", timeout = 90 })
    end
    switching.at = (switching.at - 1 + step) % #switching.apps + 1
    if switching.shown then show_switcher() end
end
local function finish_switch(commit)
    if not switching then return end
    local pick = switching.apps[switching.at]
    if switching.shown then
        switcher_seq = switcher_seq + 1
        hud_ipc('{"op":"switcher_hide","seq":' .. switcher_seq .. '}')
    end
    switching = nil
    if not commit then return end
    local w = pick.window
    if not w.mapped then
        for _, candidate in ipairs(app_order()) do
            if candidate.class == pick.class then w = candidate.window; break end
        end
    end
    if not w.mapped or not w.workspace then return end
    if w.workspace.name == "special:minimized" then
        hl.exec_cmd("aurora-desktop window restore " .. w.address)
    elseif not w.workspace.special then
        hl.dispatch(hl.dsp.focus({ window = "address:" .. w.address }))
        hl.dispatch(hl.dsp.window.bring_to_top())
    end
end
hl.bind(mod .. " + Tab",         function() switch_app(1) end)
hl.bind(mod .. " + SHIFT + Tab", function() switch_app(-1) end)
hl.bind(mod .. " + Escape",      function() release_quit(); finish_switch(false) end)
-- Unified ⌘ release handler coordinates Hold-⌘Q cancel and ⌘Tab commit cleanly.
for _, key in ipairs({ "Super_L", "Super_R" }) do
    hl.bind(key, function()
        release_quit()
        finish_switch(true)
    end, { release = true, non_consuming = true, ignore_mods = true, transparent = true })
end

-- ⌘` / ⇧⌘` cycle through the current app's windows in stable order.
local function cycle_window(step)
    local w = active()
    if not w or not w.class or w.class == "" then return end
    local windows, at = {}, nil
    each(hl.get_windows({ class = w.class }), function(o)
        table.insert(windows, o)
        if o == w then at = #windows end
    end)
    if at and #windows > 1 then
        local target = windows[(at - 1 + step) % #windows + 1]
        hl.dispatch(hl.dsp.focus({ window = "address:" .. target.address }))
        hl.dispatch(hl.dsp.window.bring_to_top())
    end
end
hl.bind(mod .. " + grave",         function() cycle_window(1) end)
hl.bind(mod .. " + SHIFT + grave", function() cycle_window(-1) end)

-- The system.
hl.bind(mod .. " + Space",       hl.dsp.exec_cmd(launchpad))
hl.bind(mod .. " + ALT + Space", hl.dsp.exec_cmd("fuzzel --config " .. state .. "/fuzzel.ini"))
hl.bind(mod .. " + comma",       hl.dsp.exec_cmd("aurora-settings"))
hl.bind(mod .. " + CTRL + q",    hl.dsp.exec_cmd(lock))
hl.bind(mod .. " + SHIFT + q",   hl.dsp.exec_cmd("aurora-desktop power logout"))
hl.bind(mod .. " + ALT + SHIFT + q", hl.dsp.exit())

-- The Mac's own keys in the top row: Spotlight (App Library) and Do Not Disturb.
hl.bind("XF86LaunchA", overview and function() overview.toggle() end or hl.dsp.exec_cmd("aurora-overview"))
hl.bind("code:225", hl.dsp.exec_cmd(launchpad))
hl.bind("code:599", hl.dsp.exec_cmd("aurora-desktop switch dnd"))

-- Screenshots, as on macOS: ⇧⌘3 full screen, ⇧⌘4 area, ⇧⌘5 screenshot menu.
-- Each capture saves to Downloads and copies; add ⌃ to copy only.
hl.bind(mod .. " + SHIFT + 3",        hl.dsp.exec_cmd("aurora-desktop screenshot full"))
hl.bind(mod .. " + SHIFT + 4",        hl.dsp.exec_cmd("aurora-desktop screenshot area"))
hl.bind(mod .. " + SHIFT + 5",        hl.dsp.exec_cmd("aurora-controlcenter --screenshot"))
hl.bind(mod .. " + CTRL + SHIFT + 3", hl.dsp.exec_cmd("aurora-desktop screenshot full-clip"))
hl.bind(mod .. " + CTRL + SHIFT + 4", hl.dsp.exec_cmd("aurora-desktop screenshot area-clip"))

-- Keys that add-ons bring along (nixos/addons), while they're switched on.
for _, add in ipairs(D.addon_keys or {}) do
    hl.bind(add.keys, hl.dsp.exec_cmd(add.command))
end

-- Desktops, as on macOS: ⌃← ⌃→ the one beside, ⌃1 to ⌃0 desktop 1 to 10
-- (add ⇧ to take the window there).
hl.bind("CTRL + left",  hl.dsp.focus({ workspace = "e-1" }))
hl.bind("CTRL + right", hl.dsp.focus({ workspace = "e+1" }))
for i = 1, 10 do
    local key = i % 10
    hl.bind("CTRL + " .. key,         hl.dsp.focus({ workspace = i }))
    hl.bind("CTRL + SHIFT + " .. key, hl.dsp.window.move({ workspace = i }))
end

-- Arranging windows: in overlapping mode ⌃⌥ arrows snap halves and ⌃⌥C centers;
-- in tiled mode ⌃⌥ arrows move focus between tiled neighbours and ⌃⌥V floats/tiles.
if overlapping then
    window_key("CTRL + ALT + left",  "left")
    window_key("CTRL + ALT + right", "right")
    window_key("CTRL + ALT + up",    "top")
    window_key("CTRL + ALT + down",  "bottom")
else
    hl.bind("CTRL + ALT + left",  hl.dsp.focus({ direction = "left" }))
    hl.bind("CTRL + ALT + right", hl.dsp.focus({ direction = "right" }))
    hl.bind("CTRL + ALT + up",    hl.dsp.focus({ direction = "up" }))
    hl.bind("CTRL + ALT + down",  hl.dsp.focus({ direction = "down" }))
    hl.bind("CTRL + ALT + v", hl.dsp.window.float({ action = "toggle" }))
end
hl.bind("CTRL + ALT + j",     hl.dsp.layout("togglesplit"))

-- Scroll through desktops with ⌘; move a window by dragging with ⌃⌘ held
-- (as on macOS), resize it with ⌃⌘ + right-click.
hl.bind(mod .. " + mouse_down", hl.dsp.focus({ workspace = "e+1" }))
hl.bind(mod .. " + mouse_up",   hl.dsp.focus({ workspace = "e-1" }))
hl.bind(mod .. " + CTRL + mouse:272", hl.dsp.window.drag(),   { mouse = true })
hl.bind(mod .. " + CTRL + mouse:273", hl.dsp.window.resize(), { mouse = true })

-- Letting go of a window you dragged up under the menu bar brings its
-- title bar back into view below the bar (aurora-desktop window tuck), so
-- it can always be grabbed again. Non-consuming: clicks go on as before.
-- When the window's place can be read here, a window well clear of the bar
-- skips the check.
if overlapping then
    hl.bind("mouse:272", function ()
        local w = active()
        if not w then return end
        local y = (type(w.at) == "table" and w.at[2]) or (type(w.position) == "table" and (w.position.y or w.position[2]))
        if type(y) == "number" and y > 4 * theme.control then return end
        hl.exec_cmd(aurora_desktop .. " window tuck " .. w.address)
    end, { release = true, non_consuming = true, ignore_mods = true, transparent = true })
end

-- Volume, brightness, mic mute and media keys with live non-focus-stealing OSD pills.
hl.bind("XF86AudioRaiseVolume",  hl.dsp.exec_cmd("aurora-desktop media volume-up"),       { locked = true, repeating = true })
hl.bind("XF86AudioLowerVolume",  hl.dsp.exec_cmd("aurora-desktop media volume-down"),     { locked = true, repeating = true })
hl.bind("XF86AudioMute",         hl.dsp.exec_cmd("aurora-desktop media volume-mute"),     { locked = true })
hl.bind("XF86AudioMicMute",      hl.dsp.exec_cmd("aurora-desktop media mic-mute"),        { locked = true })
hl.bind("XF86MonBrightnessUp",   hl.dsp.exec_cmd("aurora-desktop media brightness-up"),   { locked = true, repeating = true })
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd("aurora-desktop media brightness-down"), { locked = true, repeating = true })
hl.bind("XF86AudioNext",  hl.dsp.exec_cmd("playerctl next"),       { locked = true })
hl.bind("XF86AudioPause", hl.dsp.exec_cmd("playerctl play-pause"), { locked = true })
hl.bind("XF86AudioPlay",  hl.dsp.exec_cmd("playerctl play-pause"), { locked = true })
hl.bind("XF86AudioPrev",  hl.dsp.exec_cmd("playerctl previous"),   { locked = true })

-- The keyboard backlight follows the room's light on its own (Aurora's
-- aurora-kbd-light service), so it has no keys here.


------------------------
---- WINDOW RULES ------
------------------------

-- Window style (Settings → Desktop & Dock → Windows):
--   overlapping: like macOS. Every window floats: it opens centred at a
--                comfortable size, and you can drag it anywhere by its title
--                bar. Zoom fills the space between the menu bar and Dock.
--   tiled:       windows sit side by side; zoom gives a window its own desktop.
if overlapping then
    hl.window_rule({
        name  = "overlapping-windows",
        match = { class = ".*" },
        float = true,
    })
    -- Only normal windows: dialogs that already float keep their own size.
    hl.window_rule({
        name   = "overlapping-window-size",
        match  = { class = ".*", float = false },
        size   = { "monitor_w*0.7", "monitor_h*0.75" },
        center = true,
    })
end

-- A new window steps down and to the right of the one it would cover, so you
-- can see that it opened and still reach the one behind. Another window of
-- the same app opens beside the app's front window, at its size, wherever you
-- have moved it (as on macOS); any other window opens in the middle. When the
-- steps reach the edge they start again from the top left.
local function xy(v)
    if type(v) ~= "table" then return nil end
    return tonumber(v.x or v[1]), tonumber(v.y or v[2])
end

local function cascade(w)
    if not (w and w.mapped and w.floating and w.monitor and w.workspace) or w.workspace.special then return end
    if (tonumber(w.fullscreen) or 0) > 0 then return end
    local m, scale = w.monitor, tonumber(w.monitor.scale) or 1
    local mx, my, mw, mh = m.x, m.y, m.width / scale, m.height / scale
    local x, y = xy(w.at)
    local width, height = xy(w.size)
    if not (x and width) then return end
    -- Dialogs and small windows with a size of their own stay in the middle.
    local ordinary = math.abs(width - mw * 0.7) < 4 and math.abs(height - mh * 0.75) < 4
    local bar = has_bars and S.windows.titleBars and (theme.titleHeight or 22) or 0
    local r = type(m.reserved) == "table" and m.reserved or {}
    local left  = mx + (r.left or 0) + D.gaps_out
    local top   = my + (r.top or 0) + D.gaps_out + bar
    local right  = mx + mw - (r.right or 0) - D.gaps_out
    local bottom = my + mh - (r.bottom or 0) - D.gaps_out

    local others, front = {}, nil
    for _, o in ipairs(hl.get_windows()) do
        if o.address ~= w.address and o.mapped and not o.hidden and o.workspace and o.workspace.id == w.workspace.id then
            others[#others + 1] = o
            if o.class == w.class and (not front or o.focus_history_id < front.focus_history_id) then front = o end
        end
    end
    local step = theme.control
    local nx, ny = x, y
    if ordinary and front then
        local fx, fy = xy(front.at)
        local fw, fh = xy(front.size)
        -- Not beside a zoomed or snapped window, or a dialog.
        if fx and fw > mw * 0.35 and fh > mh * 0.35 and fw < (right - left) * 0.94 and fh < (bottom - top) * 0.94 then
            nx, ny, width, height = fx + step, fy + step, fw, fh
        end
    end
    local function taken()
        for _, o in ipairs(others) do
            local ox, oy = xy(o.at)
            if ox and math.abs(ox - nx) < step / 2 and math.abs(oy - ny) < step / 2 then return true end
        end
        return false
    end
    for _ = 1, 24 do
        if nx + width > right or ny + height > bottom then
            nx, ny = left, top
        elseif not taken() then
            break
        else
            nx, ny = nx + step, ny + step
        end
    end
    local which = "address:" .. w.address
    local ow, oh = xy(w.size)
    if math.abs(ow - width) > 1 or math.abs(oh - height) > 1 then
        hl.dispatch(hl.dsp.window.resize({ x = width, y = height, window = which }))
    end
    if math.abs(nx - x) > 1 or math.abs(ny - y) > 1 or ow ~= width then
        hl.dispatch(hl.dsp.window.move({ x = math.floor(nx), y = math.floor(ny), window = which }))
    end
end
if overlapping then hl.on("window.open", cascade) end

-- In overlapping style, windows stay floating, so they can always be moved.
-- Apps asking to be maximized (their own green button, or Chrome reopening
-- "maximized") get our zoom instead: Hyprland's maximize is a kind of full
-- screen, edge to edge, that can't be dragged.
if overlapping then
    hl.on("window.fullscreen", function (w)
        if w and w.fullscreen == 1 then
            hl.exec_cmd("aurora-desktop window zoom " .. w.address)
        end
    end)
end

-- Reconcile the saved tiling transaction before any fallback centering.
local function reconcile()
    hl.exec_cmd(aurora_desktop .. " reconcile")
end
hl.on("config.reloaded", reconcile)
hl.on("monitor.removed", reconcile)
hl.bind("CTRL + ALT + r", hl.dsp.exec_cmd(aurora_desktop .. " restore-all"))

-- A Dock asking to minimize a window sends it to the Dock like ours.
hl.on("window.minimize", function (w, minimized)
    if w and minimized ~= false and minimized ~= 0 then
        hide(w)
    end
end)

-- Clicking a minimized window in the Dock brings it back to this desktop.
hl.on("window.active", function (w)
    if w and w.workspace and (w.workspace.name == "special:minimized" or w.workspace.name == "special:parked") then
        hl.exec_cmd("aurora-desktop window restore " .. w.address)
    end
end)

hl.window_rule({
    -- Fix some dragging issues with XWayland.
    name  = "fix-xwayland-drags",
    match = {
        class      = "^$",
        title      = "^$",
        xwayland   = true,
        float      = true,
        fullscreen = false,
        pin        = false,
    },
    no_focus = true,
})

-- Suppress duplicate system decorations for apps with their own controls.
if has_bars then
    hl.window_rule({
        name  = "own-title-bar",
        match = { class = D.own_title_bar },
        ["hyprbars:no_bar"] = true,
    })
end

-- The Terminal is dark in both themes, so its strip is as well.
if has_bars then
    hl.window_rule({
        name  = "terminal-title-bar",
        match = { class = "^foot(client)?$" },
        ["hyprbars:bar_color"] = theme.terminal,
    })
end

-- Settings opens as a floating, centred window, like on macOS.
hl.window_rule({
    name   = "settings-window",
    match  = { class = "^dev\\.aurora\\.Settings$" },
    float  = true,
    size   = { 980, 680 },
    center = true,
})

-- Setup, the first window anyone sees, is one card in the middle.
hl.window_rule({
    name   = "setup-window",
    match  = { class = "^dev\\.aurora\\.Setup$" },
    float  = true,
    size   = { 720, 660 },
    center = true,
})

-- Camera (Snapshot) opens at the camera's own 16:9 shape. Snapshot lays its
-- controls over the picture, so a 16:9 window has no black band. At 600 px
-- tall or less Snapshot uses its landscape layout: window buttons in one row
-- at the top and the shutter row at the bottom. Taller and wider than 4:3,
-- it stacks the window buttons in a side column instead.
if overlapping then
    hl.window_rule({
        name   = "camera-window",
        match  = { class = "^org\\.gnome\\.Snapshot$" },
        size   = { 1056, 594 },
        center = true,
    })
end

-- Timer is a small window, not a 70% one: a few buttons and a countdown.
if overlapping then
    hl.window_rule({
        name   = "timer-window",
        match  = { class = "^dev\\.aurora\\.Timer$" },
        size   = { 360, 320 },
        center = true,
    })
end

-- The battery limit's password prompt floats too.
hl.window_rule({
    name   = "float-helpers",
    match  = { class = "^aurora-apply$" },
    float  = true,
    center = true,
})

-- See-through surfaces blur what's behind them: the Dock, notifications and
-- popups, as on macOS. Only the surface itself, never its soft shadow (at
-- most 35% opaque), so nothing gets a blurred box around it.
-- The menu bar itself is clear: it sits on the wallpaper, and windows never
-- rest under it (they tuck back below). Blurring it drew the wallpaper's
-- shapes a second time, smeared, in a strip along the top.
hl.layer_rule({
    name  = "blur-panels",
    match = { namespace = "^(aurora-notification|nwg-dock|aurora-popup|aurora-menu)$" },
    blur  = true,
    ignore_alpha = 0.5,
})

-- Windows aren't blurred. An app's menu or tooltip that draws its own
-- shadow is a see-through window, and blurring it blurred the whole
-- rectangle, shadow included: a smeared box around a small menu.
hl.window_rule({
    name    = "no-window-blur",
    match   = { class = ".*" },
    no_blur = true,
})

-- Aurora's popups (App Library, Control Center, the menu-bar menus) and
-- notification banners animate themselves: popups grow out of the icon or
-- corner you clicked, banners slide in.
hl.layer_rule({
    name    = "aurora-popups-own-motion",
    match   = { namespace = "^(aurora-popup|aurora-menu|aurora-bar|aurora-notification|aurora-overview|aurora-notch)$" },
    no_anim = true,
})
