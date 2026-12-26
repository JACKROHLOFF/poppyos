# The desktop: Hyprland, the apps around it, and Aurora's own pieces.
#
# What the desktop looks like and does is chosen in settings.json and
# applied live by `aurora-desktop` (aurora-apps/), so changing a setting
# needs no rebuild. This file installs the programs and sets the few things
# that must be system-wide.
{ config, lib, pkgs, poppyHw, ... }:
let
  cfg = config.poppyos.desktop;
  defaults = builtins.fromJSON (builtins.readFile ./aurora-apps/aurora/defaults.json);
  settings = lib.recursiveUpdate defaults.settings (builtins.fromJSON (builtins.readFile ./settings.json));
  theme = defaults.theme;

  aurora-apps = pkgs.callPackage ./aurora-apps { };


  # The PoppyOS wallpaper: Wildflowers, poppies and lupines under the
  # mountains, at the built-in screen's own 3456 × 2234. The @2x copy
  # (6912 × 4468) is used by itself on screens bigger than that. Add your own
  # pictures to ~/Pictures/Wallpapers to choose them in Settings → Appearance.
  wallpapers = pkgs.runCommand "poppyos-wallpapers" { } ''
    mkdir -p $out/share/poppyos
    cp -r ${./design} $out/share/poppyos/design
    install -Dm644 ${./wallpapers/wildflowers.jpg} $out/share/backgrounds/wildflowers.jpg
    install -Dm644 ${./wallpapers + "/@2x/wildflowers.jpg"} "$out/share/backgrounds/@2x/wildflowers.jpg"
  '';

  # Files' right-click additions, and its PoppyOS look.
  filesExtensions = pkgs.runCommand "poppyos-files-extensions" { } ''
    install -Dm644 ${./nautilus/copy-pathname.py} $out/share/nautilus-python/extensions/poppyos-copy-pathname.py
    install -Dm644 ${./nautilus/poppy-look.py} $out/share/nautilus-python/extensions/poppyos-look.py
    install -Dm644 ${./nautilus/mac-apps.py} $out/share/nautilus-python/extensions/poppyos-mac-apps.py
  '';

  # Built in plugins/default.nix so CI can compile them against a new Hyprland
  # before an update reaches the Mac (tests/check_upstream.sh).
  plugins = import ./plugins {
    inherit pkgs;
    hyprbarsPatch = cfg.hyprbarsPatch.enable;
    hyprbarsMarks = cfg.hyprbarsMarks.enable;
    overviewPlugin = cfg.overviewPlugin.enable;
  };
  inherit (plugins) hyprbars workspaces overview;

  waybarPkg =
    if cfg.waybarAnchorPatch.enable then
      pkgs.waybar.overrideAttrs (o: {
        patches = (o.patches or [ ]) ++ [ ./plugins/waybar-anchor.patch ];
      })
    else
      pkgs.waybar;

  # Touch ID that survives sleep, and a shake for a wrong attempt. The marker
  # tells aurora-desktop which hyprlock it is writing settings for.
  hyprlockPkg =
    if cfg.hyprlockTouchId.enable then
      pkgs.hyprlock.overrideAttrs (o: {
        patches = (o.patches or [ ]) ++ [ ./plugins/hyprlock-touchid.patch ];
        postInstall = (o.postInstall or "") + ''
          mkdir -p $out/share/poppyos && touch $out/share/poppyos/hyprlock-touchid
        '';
      })
    else
      pkgs.hyprlock;

  # The Dock's GTK bindings (gotk4) take many minutes to compile and print
  # nothing meanwhile, so a switch looks stuck at "Building subPackage .". The
  # patched Dock can't be downloaded, so without help every Dock change pays
  # that again. This builds stock nwg-dock-hyprland once and keeps its Go build
  # cache; it changes only when nixpkgs' Dock, Go or GTK do. The patched Dock
  # starts from that cache, so editing dock-aurora.go recompiles only the Dock.
  # Go checks every cache entry against its inputs, so a stale one is rebuilt.
  dockGoCache = pkgs.nwg-dock-hyprland.overrideAttrs (o: {
    pname = "nwg-dock-hyprland-gocache";
    # Same vendored modules (and store path) as the Dock itself.
    goModules = pkgs.nwg-dock-hyprland.goModules;
    doCheck = false;
    dontWrapGApps = true;
    postInstall = "";
    installPhase = ''
      runHook preInstall
      cp -r "$GOCACHE" $out
      runHook postInstall
    '';
    # Stripping or patching would corrupt the cached objects.
    dontFixup = true;
    disallowedReferences = [ ];
  });

  dockPkg =
    if cfg.dockPatch.enable then
      pkgs.nwg-dock-hyprland.overrideAttrs (o: {
        postConfigure = (o.postConfigure or "") + ''
          mkdir -p "$GOCACHE"
          cp -r --no-preserve=mode ${dockGoCache}/. "$GOCACHE"/
        '';
        postPatch = (o.postPatch or "") + ''
          cp ${./dock-aurora.go} aurora_dock.go
          cp ${./dock-motion.c} dock-motion.c
          cp ${./dock-visitor.h} dock-visitor.h
          cp ${./dock-icons.h} dock-icons.h
          substituteInPlace tools.go \
            --replace-fail 'button.SetTooltipText(getName(ID))' 'auroraApp(button, ID, 0); button.SetTooltipText(getName(ID))' \
            --replace-fail 'button.SetTooltipText(getName(t.Class))' 'auroraApp(button, t.Class, 1); button.SetTooltipText(getName(t.Class))' \
            --replace-fail 'launch(ID)' 'auroraLaunch(button, ID)' \
            --replace-fail 'gtk.NewLabel(fmt.Sprintf("%s (%v)", title, instance.Workspace.Name))' 'auroraWindowLabel(instance, instances)'
          substituteInPlace main.go --replace-fail "mainBox.ShowAll()" "auroraStems(mainBox); mainBox.ShowAll()"
          substituteInPlace hypr.go --replace-fail \
            "\"dispatch hl.dsp.focus({ window = 'address:%s' })\"" \
            "\"eval hl.dispatch(hl.dsp.focus({ window = 'address:%s' })); hl.dispatch(hl.dsp.window.bring_to_top())\""
          substituteInPlace tools.go \
            --replace-fail $'\tpixbuf, e := createPixbuf(name, size)' \
              $'\tif image := auroraIcon(name, size); image != nil {\n\t\treturn image, nil\n\t}\n\tpixbuf, e := createPixbuf(name, size)' \
            --replace-fail $'\t\t\timage := gtk.NewImageFromPixbuf(pixbuf)' \
              $'\t\t\timage := auroraIcon(*ico, imgSizeScaled)\n\t\t\tif image == nil {\n\t\t\t\timage = gtk.NewImageFromPixbuf(pixbuf)\n\t\t\t}' \
            --replace-fail $'\t\t\t\tcmd = l\n' $'\t\t\t\tcmd = auroraExec(path, l)\n' \
            --replace-fail $'\t\tfor _, instance := range instances {\n\t\t\tcloseWindow(instance.Address)\n\t\t}' \
              $'\t\tauroraCloseAll(instances)'
          substituteInPlace tools.go \
            --replace-fail 'img = gtk.NewImageFromPixbuf(pixbuf)' 'img = auroraDots(pixbuf, len(instances), vertical)'
          cp ${./dock-drag.h} dock-drag.h
          patch -p1 < ${./plugins/dock-events.patch}
          substituteInPlace hypr.go --replace-fail 'activeClient, _ = getActiveWindow()' 'activeClient = &client{}'
        '';
      })
    else
      pkgs.nwg-dock-hyprland;

  hyprlandConfig = pkgs.callPackage ./hyprland-config.nix {
    inherit aurora-apps hyprbars;
    workspaces = if cfg.workspacesPlugin.enable then workspaces else null;
    overview = if cfg.overviewPlugin.enable then overview else null;
  };
in
{
  options.poppyos.desktop = {
    hyprbarsPatch.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Patch hyprbars to show title-bar buttons on the focused or hovered window; disable if upstream hyprbars adopts this.";
    };
    hyprbarsMarks.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Draw the title-bar buttons' close, minimize and zoom marks centred on their circles instead of as font glyphs; disable if upstream hyprbars centres icons by their ink.";
    };
    menuBarCheck.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Build the menu bar's end-to-end check (aurora-apps/menubar-check.nix) with the system, so an update that would leave the menu bar empty or its File and Edit menus dead fails to build instead of being switched to.";
    };
    waybarAnchorPatch.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Patch Waybar to export clicked widget geometry (WAYBAR_WIDGET_*) for menu anchoring; disable if upstream Waybar adopts this.";
    };
    hyprlockTouchId.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Patch hyprlock to take the fingerprint reader back after sleep instead of counting a failed attempt, and to shake on a wrong one; disable once upstream hyprlock handles verify-disconnected.";
    };
    dockPatch.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Apply PoppyOS HiDPI icon and focus-raise patches (dock-aurora.go) to nwg-dock-hyprland; disable to use stock upstream nwg-dock-hyprland.";
    };
    workspacesPlugin.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Build and load the optional poppy-workspaces Hyprland plugin for opt-in wallpaper motion.";
    };
    overviewPlugin.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Build and load the poppy-overview Hyprland plugin, which draws the three-finger overview; disable to use the GTK overview (aurora-overview) instead.";
    };
    focusStereo.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Install the optional Focus Stereo PipeWire filter chain (92-aurora-stereo).";
    };
    celluloidVaapi.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Default Celluloid to --hwdec=vaapi via dconf; disable if upstream Aurora configures it.";
    };
  };

  config = {
  assertions = [
    {
      assertion = builtins.isInt settings.display.scale || builtins.isFloat settings.display.scale;
      message = "aurora-mac-config: display.scale in settings.json must be a number, such as 2 or 1.5.";
    }
    {
      assertion = builtins.match "#?[0-9a-fA-F]{6}" settings.appearance.accent != null;
      message = "aurora-mac-config: appearance.accent in settings.json must be six hex digits, such as 7aa2f7.";
    }
  ];

  programs.hyprland.enable = lib.mkDefault true;

  # Building the system runs the menu bar from end to end; if its menus
  # would be missing or do nothing, the build (and so the update) stops.
  system.checks = lib.optional cfg.menuBarCheck.enable
    (pkgs.callPackage ./aurora-apps/menubar-check.nix { inherit aurora-apps; });

  # Hyprland 0.57 reads Lua. With no ~/.config/hypr/hyprland.lua, it uses
  # this system-wide file, so the whole desktop lives in this repository.
  environment.etc."xdg/hypr/hyprland.lua".text = hyprlandConfig;

  environment.systemPackages = with pkgs; [
    seahorse
    age # offline recovery of the encrypted keyring archive
    (writeShellApplication {
      name = "poppyos-keyring-backup";
      runtimeInputs = [ age gnutar coreutils ];
      text = builtins.readFile ./keyring-backup.sh;
    })
    aurora-apps # aurora-desktop, Settings, Launchpad, Control Center
    # Web browser (the default). It keeps passwords and sign-ins in the
    # keyring, so they're encrypted with your login password.
    (google-chrome.override { commandLineArgs = "--ozone-platform=wayland --enable-wayland-ime --password-store=gnome-libsecret"; })
    nautilus # Files
    nautilus-python # lets Files load our right-click additions (nautilus/)
    filesExtensions
    loupe # pictures (Image Viewer)
    celluloid # videos and music
    gnome-text-editor # plain text files
    foot # terminal
    waybarPkg
    dockPkg
    # Plain notifications, when the Control Center is off (it shows them
    # otherwise). Without its D-Bus file, so it can't start by itself and
    # take notifications away from the Control Center.
    (mako.overrideAttrs (o: { postInstall = (o.postInstall or "") + "rm -rf $out/share/dbus-1"; }))
    hyprpaper # wallpaper
    fuzzel # quick app search (⌥⌘Space) and "are you sure?" prompts
    hyprlockPkg # lock screen: wallpaper, your name, password (or Touch ID)
    swaylock # plain lock screen, if hyprlock is ever missing
    swayidle # locks after inactivity and before sleep
    brightnessctl # screen brightness
    playerctl # media keys
    grim # screenshots
    slurp # pick an area for screenshots
    wl-clipboard # copy and paste from the command line
    zip # make .zip files
    unzip # open .zip files
    libnotify # notify-send
    xdg-utils # lets apps open links in the default browser
    apple-cursor # the Mac's own pointer (black arrow, hand, text beam)
    adwaita-icon-theme # fallback icons
    papirus-icon-theme # app icons; folders and files are ours (aurora-apps/aurora/files.py)
    adw-gtk3 # makes older (GTK 3) apps match the newer ones
    wallpapers
  ];
  # Settings → Appearance looks for wallpapers here; NixOS doesn't link it by default.
  environment.pathsToLink = [ "/share/poppyos" "/share/backgrounds" "/share/nautilus-python/extensions" ];

  # Chrome opens links, web pages and PDFs; Files opens folders.
  xdg.mime.defaultApplications = lib.genAttrs [
    "text/html"
    "x-scheme-handler/http"
    "x-scheme-handler/https"
    "x-scheme-handler/about"
    "x-scheme-handler/unknown"
    "application/pdf"
  ] (_: "google-chrome.desktop") // {
    "inode/directory" = "org.gnome.Nautilus.desktop";
  }
  // lib.genAttrs [ "image/png" "image/jpeg" "image/gif" "image/webp" "image/heic" "image/avif" "image/tiff" "image/bmp" "image/svg+xml" ]
    (_: "org.gnome.Loupe.desktop")
  // lib.genAttrs [ "video/mp4" "video/quicktime" "video/webm" "video/x-matroska" "video/mpeg"
                    "audio/mpeg" "audio/mp4" "audio/flac" "audio/ogg" "audio/x-wav" "audio/aac" ]
    (_: "io.github.celluloid_player.Celluloid.desktop")
  // lib.genAttrs [ "text/plain" "text/markdown" "application/json" "text/x-log" ]
    (_: "org.gnome.TextEditor.desktop");

  # Match the initial PoppyOS palette, icons, cursor and font. GTK apps
  # read these from dconf.
  programs.dconf.enable = lib.mkDefault true;
  programs.dconf.profiles.user.databases = [
    {
      settings = (lib.optionalAttrs cfg.celluloidVaapi.enable {
        # Celluloid embeds libmpv and ignores mpv.conf by default. Prefer
        # Apple's decoder for supported streams, with software fallback.
        "io/github/celluloid-player/celluloid".mpv-options = "--hwdec=vaapi";
      }) // {
        "org/gnome/desktop/interface" = {
          color-scheme = "prefer-${settings.appearance.theme}";
          gtk-theme = if settings.appearance.theme == "dark" then "adw-gtk3-dark" else "adw-gtk3";
          icon-theme = if settings.appearance.theme == "dark" then "Papirus-Dark" else "Papirus-Light";
          cursor-theme = theme.cursor.theme;
          cursor-size = lib.gvariant.mkInt32 theme.cursor.size;
          font-name = "${theme.font} 11";
          monospace-font-name = "${theme.fontMono} 11";
          font-hinting = "slight";
          font-antialiasing = "grayscale";
          enable-animations = true;
        };
        # Apps that draw their own title bar (Chrome, Files, Settings) put
        # close, minimize and zoom on the left, like macOS and Hyprland's bars.
        "org/gnome/desktop/wm/preferences".button-layout = ":";
      };
    }
  ];

  # The same cursor everywhere, including apps that ignore dconf.
  environment.sessionVariables = {
    XCURSOR_THEME = theme.cursor.theme;
    XCURSOR_SIZE = toString theme.cursor.size;
    NIXOS_OZONE_WL = "1"; # Electron and Chrome draw natively on Wayland
    # Where Files finds nautilus-python, which loads our additions to it.
    NAUTILUS_4_EXTENSION_DIR = "${pkgs.nautilus-python}/lib/nautilus/extensions-4";
  };

  services.gvfs.enable = lib.mkDefault true; # Trash, USB drives and network places in Files
  services.upower.enable = lib.mkDefault true; # battery details in Settings (Aurora also defaults this on)

  # Focus Stereo: an extra output in Settings → Sound that softens
  # muddy low mids (−1.5 dB around 300 Hz) and blends 6% of each speaker
  # into the other, then plays through the real speakers or headphones. It
  # never raises the volume, so the speakers' own safety limit still holds,
  # and it's only used when picked.
  services.pipewire.extraConfig.pipewire = lib.mkIf cfg.focusStereo.enable {
    "92-aurora-stereo" = builtins.fromJSON (builtins.readFile ./aurora-stereo.json);
  };

  # A password keyring, so apps (Claude, Chrome, VS Code…) stay signed in.
  # It opens with your login password when you log in.
  services.gnome.gnome-keyring.enable = lib.mkDefault true;
  security.pam.services.login.enableGnomeKeyring = lib.mkDefault true;

  # Asks for your password when an app needs permission (mounting a drive,
  # installing a printer). Without it those requests fail without a word.
  systemd.packages = [ pkgs.hyprpolkitagent ];
  systemd.user.services.hyprpolkitagent.wantedBy = [ "graphical-session.target" ];

  # Printing: printers on your network (AirPrint) show up by themselves.
  services.printing.enable = lib.mkDefault true;
  services.avahi = {
    enable = lib.mkDefault true;
    nssmdns4 = lib.mkDefault true;
  };

  # File open and save dialogs, for Chrome and other apps.
  # Aurora's modules/flatpak.nix already adds xdg-desktop-portal-gtk on minimal;
  # only add it here when Aurora Flatpak is disabled to avoid duplicates.
  xdg.portal.extraPortals =
    lib.mkIf (!(poppyHw.on [ "aurora" "flatpak" "enable" ]))
      [ pkgs.xdg-desktop-portal-gtk ];
  xdg.portal.config.hyprland = {
    default = lib.mkDefault [ "hyprland" "gtk" ];
    "org.freedesktop.impl.portal.FileChooser" = lib.mkDefault [ "gtk" ];
  };

  fonts.packages = with pkgs; [
    inter # the desktop's font, close to Apple's San Francisco
    jetbrains-mono # code and the terminal
    noto-fonts
    noto-fonts-color-emoji
    liberation_ttf # stands in for Arial, Times and Courier, so web pages keep their layout
    nerd-fonts.symbols-only # the icons in the menu bar and Control Center
  ];

  # Web pages and apps that ask for "a sans-serif font" get the same one as
  # the rest of the desktop.
  fonts.fontconfig.defaultFonts = {
    sansSerif = [ theme.font "Noto Sans" ];
    serif = [ "Noto Serif" ];
    monospace = [ theme.fontMono "Noto Sans Mono" ];
    emoji = [ "Noto Color Emoji" ];
  };

  # The Retina screen needs no hinting tricks: smooth, unhinted-looking text
  # like macOS, without coloured fringes.
  fonts.fontconfig.hinting.style = "slight";
  fonts.fontconfig.subpixel.rgba = "none";

  # Websites written for Macs ask for Apple's fonts by name. Without these
  # rules they got odd stand-ins (Helvetica became "TeX Gyre Heros"). Arial
  # keeps Liberation Sans, which has the same letter widths, so layouts hold.
  fonts.fontconfig.localConf =
    let
      alias = names: font: lib.concatMapStrings (n: ''
        <match target="pattern">
          <test qual="any" name="family"><string>${n}</string></test>
          <edit name="family" mode="assign" binding="strong"><string>${font}</string></edit>
        </match>
      '') names;
    in
    ''
      <?xml version="1.0"?>
      <!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
      <fontconfig>
      ${alias [ "system-ui" "-apple-system" "BlinkMacSystemFont" "Helvetica" "Helvetica Neue"
                "SF Pro" "SF Pro Text" "SF Pro Display" ".AppleSystemUIFont" "Segoe UI" "Lucida Grande" ] theme.font}
      ${alias [ "Menlo" "Monaco" "SF Mono" "Consolas" "ui-monospace" ] theme.fontMono}
      </fontconfig>
    '';

  # Start Hyprland after you log in on the first text screen. If it ever
  # fails, you land back at the text screen; the other text screens
  # (Ctrl+Alt+F2 and up) never start it. To stay at text: touch ~/.no-desktop
  environment.loginShellInit = lib.mkIf (!config.services.greetd.enable) ''
    if [ -z "''${WAYLAND_DISPLAY:-}" ] && [ "''${XDG_VTNR:-}" = 1 ] \
      && [ ! -e "$HOME/.no-desktop" ] && command -v start-hyprland >/dev/null 2>&1; then
      start-hyprland
    fi
  '';
  };
}
