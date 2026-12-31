#!/bin/sh
# Installs padmouse for the current user, or upgrades an existing install.
# Usage: ./install.sh [--uninstall]
set -eu

here=$(cd "$(dirname "$0")" && pwd)
data="${XDG_DATA_HOME:-$HOME/.local/share}"
bin="$HOME/.local/bin/padmouse"
desktop="$data/applications/padmouse.desktop"
autostart="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/padmouse.desktop"
rules=/etc/udev/rules.d/60-padmouse.rules
module=/etc/modules-load.d/padmouse.conf

# Stops a running copy and waits for it, so a new one can start.
stop_running() {
    [ -x "$bin" ] && "$bin" stop 2>/dev/null || return 1
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        "$bin" status >/dev/null 2>&1 || return 0
        sleep 0.3
    done
}

if [ "$(id -u)" -eq 0 ]; then
    echo "Run this as your normal user. It uses sudo where needed." >&2
    exit 1
fi

if [ "${1:-}" = "--uninstall" ]; then
    stop_running || true
    rm -f "$bin" "$desktop" "$autostart" "$data/padmouse/padmouse" "$data/padmouse/settings.html"
    rmdir "$data/padmouse" 2>/dev/null || true
    echo "Removing the udev rule (needs sudo)..."
    sudo rm -f "$rules" "$module"
    sudo udevadm control --reload 2>/dev/null || true
    echo "Uninstalled. Your config is still in ${XDG_CONFIG_HOME:-$HOME/.config}/padmouse"
    exit 0
elif [ $# -gt 0 ]; then
    echo "Usage: $0 [--uninstall]" >&2
    exit 1
fi

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
    echo "padmouse needs Python 3.8 or newer." >&2
    exit 1
fi

# System files come first: if this fails, the old version is left untouched.
# Updates from the settings window can't ask for a password, and rarely need to.
if ! cmp -s "$here/60-padmouse.rules" "$rules" || [ ! -e "$module" ] ||
    { [ ! -w /dev/uinput ] && [ -t 0 ]; }; then
    if [ ! -t 0 ] && ! sudo -n true 2>/dev/null; then
        echo "This version needs your password. Run 'padmouse update' in a terminal." >&2
        exit 1
    fi
    echo "Allowing access to /dev/uinput (needs sudo)..."
    sudo mkdir -p "$(dirname "$rules")" "$(dirname "$module")"
    sudo install -m 644 "$here/60-padmouse.rules" "$rules"
    echo uinput | sudo tee "$module" >/dev/null
    sudo modprobe uinput 2>/dev/null || true
    sudo udevadm control --reload 2>/dev/null || true
    sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput 2>/dev/null || true
    sudo udevadm settle 2>/dev/null || true
fi

restart=no
if stop_running; then restart=yes; fi

# A symlink keeps the program next to its settings page.
mkdir -p "$data/padmouse" "$(dirname "$bin")" "$(dirname "$desktop")" "$(dirname "$autostart")"
install -m 644 "$here/settings.html" "$data/padmouse/settings.html"
install -m 755 "$here/padmouse" "$data/padmouse/padmouse"
ln -sf "$data/padmouse/padmouse" "$bin"

entry() {
    cat <<END
[Desktop Entry]
Type=Application
Name=padmouse
Comment=Control the desktop with an Xbox controller
Exec="$bin"$1
Icon=input-gaming
Terminal=false
Categories=Utility;
END
}
entry " settings" > "$desktop"
entry "" > "$autostart"

if [ "$restart" = yes ]; then
    nohup "$bin" >/dev/null 2>&1 &
fi

echo
if [ -w /dev/uinput ]; then
    echo "Installed. padmouse starts at every login. To start it now or change its"
    echo "settings, open padmouse from your app menu or run: $bin settings"
else
    echo "Installed. Reboot to finish; padmouse then starts at login."
fi
