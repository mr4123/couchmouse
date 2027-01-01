#!/bin/sh
# Installs couchmouse for the current user, or upgrades an existing install.
# Usage: ./install.sh [--uninstall]
set -eu

here=$(cd "$(dirname "$0")" && pwd)
# Python imports from the current folder, which could be one full of downloads.
cd /
data="${XDG_DATA_HOME:-$HOME/.local/share}"
bin="$HOME/.local/bin/couchmouse"
desktop="$data/applications/couchmouse.desktop"
autostart="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/couchmouse.desktop"
rules=/etc/udev/rules.d/60-couchmouse.rules
module=/etc/modules-load.d/couchmouse.conf
# Before version 1.2 the project was called padmouse.
old=padmouse
old_rules=/etc/udev/rules.d/60-$old.rules
old_module=/etc/modules-load.d/$old.conf

# Stops a running copy and waits for it, so a new one can start.
stop_running() {
    [ -x "$1" ] && "$1" stop 2>/dev/null || return 1
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        "$1" status >/dev/null 2>&1 || return 0
        sleep 0.3
    done
}

venv="$data/couchmouse/venv"

has_qt() {
    python3 -c 'import PyQt6.QtWidgets, PyQt6.QtNetwork' 2>/dev/null ||
        python3 -c 'import PySide6.QtWidgets, PySide6.QtNetwork' 2>/dev/null ||
        "$venv/bin/python" -c 'import PyQt6.QtWidgets, PyQt6.QtNetwork' 2>/dev/null
}

# The settings window needs Qt. The distro's package matches the desktop's look;
# a private copy is the fallback, such as on distros with a read-only system.
install_qt() {
    has_qt && return
    if [ -t 0 ] || sudo -n true 2>/dev/null; then
        echo "Installing PyQt6 for the settings window (needs sudo)..."
        if command -v pacman; then sudo pacman -S --needed --noconfirm python-pyqt6
        elif command -v apt-get; then sudo apt-get install -y python3-pyqt6
        elif command -v dnf; then sudo dnf install -y python3-pyqt6
        elif command -v zypper; then sudo zypper --non-interactive install python3-PyQt6
        elif command -v apk; then sudo apk add py3-qt6
        elif command -v xbps-install; then sudo xbps-install -y python3-PyQt6
        fi >/dev/null || true
        has_qt && return
    fi
    echo "Downloading a private copy of PyQt6..."
    python3 -m venv --clear "$venv" && "$venv/bin/python" -m pip install -q --only-binary :all: PyQt6 || true
    has_qt && return
    rm -rf "$venv"
    echo "Couldn't install PyQt6. Controller control works, but the settings window" >&2
    echo "won't open until you install PyQt6 from your distro's packages." >&2
}

if [ "$(id -u)" -eq 0 ]; then
    echo "Run this as your normal user. It uses sudo where needed." >&2
    exit 1
fi

if [ "${1:-}" = "--uninstall" ]; then
    stop_running "$bin" || true
    rm -f "$bin" "$desktop" "$autostart" "$data/couchmouse/couchmouse" "$data/couchmouse/couchmouse_gui.py"
    rm -rf "$data/couchmouse/venv"
    rmdir "$data/couchmouse" 2>/dev/null || true
    echo "Removing the udev rule (needs sudo)..."
    sudo rm -f "$rules" "$module"
    sudo udevadm control --reload 2>/dev/null || true
    echo "Uninstalled. Your config is still in ${XDG_CONFIG_HOME:-$HOME/.config}/couchmouse"
    exit 0
elif [ $# -gt 0 ]; then
    echo "Usage: $0 [--uninstall]" >&2
    exit 1
fi

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
    echo "couchmouse needs Python 3.8 or newer." >&2
    exit 1
fi

# System files come first: if this fails, the old version is left untouched.
# Updates from the settings window can't ask for a password, and rarely need to.
if ! cmp -s "$here/60-couchmouse.rules" "$rules" || [ ! -e "$module" ] || [ -e "$old_rules" ] ||
    { [ ! -w /dev/uinput ] && [ -t 0 ]; }; then
    if [ ! -t 0 ] && ! sudo -n true 2>/dev/null; then
        echo "This version needs your password. Run 'couchmouse update' in a terminal." >&2
        exit 1
    fi
    echo "Allowing access to /dev/uinput (needs sudo)..."
    sudo mkdir -p "$(dirname "$rules")" "$(dirname "$module")"
    sudo install -m 644 "$here/60-couchmouse.rules" "$rules"
    sudo rm -f "$old_rules" "$old_module"
    echo uinput | sudo tee "$module" >/dev/null
    sudo modprobe uinput 2>/dev/null || true
    sudo udevadm control --reload 2>/dev/null || true
    sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput 2>/dev/null || true
    sudo udevadm settle 2>/dev/null || true
fi

install_qt

restart=no
if stop_running "$bin"; then restart=yes; fi

# Replace an install under the old name, keeping its config.
old_bin="$HOME/.local/bin/$old"
config="${XDG_CONFIG_HOME:-$HOME/.config}"
if stop_running "$old_bin"; then restart=yes; fi
rm -f "$old_bin" "$data/applications/$old.desktop" "$config/autostart/$old.desktop" \
    "$data/$old/$old" "$data/$old/settings.html"
rmdir "$data/$old" 2>/dev/null || true
if [ -d "$config/$old" ] && [ ! -e "$config/couchmouse" ]; then
    mv "$config/$old" "$config/couchmouse"
    if [ -f "$config/couchmouse/config.ini" ]; then
        sed -i "/^#/s/$old/couchmouse/g" "$config/couchmouse/config.ini"
    fi
fi

# A symlink keeps the program next to its settings page.
mkdir -p "$data/couchmouse" "$(dirname "$bin")" "$(dirname "$desktop")" "$(dirname "$autostart")"
install -m 644 "$here/couchmouse_gui.py" "$data/couchmouse/couchmouse_gui.py"
rm -f "$data/couchmouse/settings.html"  # the browser page used before 1.3
install -m 755 "$here/couchmouse" "$data/couchmouse/couchmouse"
ln -sf "$data/couchmouse/couchmouse" "$bin"

entry() {
    cat <<END
[Desktop Entry]
Type=Application
Name=couchmouse
Comment=Control the desktop with an Xbox controller
Exec="$bin"$1
Icon=input-gaming
Terminal=false
Categories=Utility;
END
}
entry "" > "$desktop"
entry " run" > "$autostart"

if [ "$restart" = yes ]; then
    nohup "$bin" run >/dev/null 2>&1 &
fi

echo
if [ -w /dev/uinput ]; then
    echo "Installed. couchmouse starts at every login. To start it now or change its"
    echo "settings, open couchmouse from your app menu or run: $bin"
else
    echo "Installed. Reboot to finish; couchmouse then starts at login."
fi
