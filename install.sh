#!/bin/sh
# Installs padmouse for the current user. Usage: ./install.sh [--uninstall]
set -eu

here=$(cd "$(dirname "$0")" && pwd)
bin="$HOME/.local/bin/padmouse"
desktop="${XDG_DATA_HOME:-$HOME/.local/share}/applications/padmouse.desktop"
autostart="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/padmouse.desktop"
rules=/etc/udev/rules.d/60-padmouse.rules
module=/etc/modules-load.d/padmouse.conf

if [ "$(id -u)" -eq 0 ]; then
    echo "Run this as your normal user. It uses sudo where needed." >&2
    exit 1
fi

if [ "${1:-}" = "--uninstall" ]; then
    [ ! -x "$bin" ] || "$bin" stop 2>/dev/null || true
    rm -f "$bin" "$desktop" "$autostart"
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

[ ! -x "$bin" ] || "$bin" stop 2>/dev/null || true
mkdir -p "$(dirname "$bin")" "$(dirname "$desktop")" "$(dirname "$autostart")"
install -m 755 "$here/padmouse" "$bin"
cat > "$desktop" <<END
[Desktop Entry]
Type=Application
Name=padmouse
Comment=Control the desktop with an Xbox controller
Exec="$bin"
Icon=input-gaming
Terminal=false
Categories=Utility;
END
cp "$desktop" "$autostart"

echo "Allowing access to /dev/uinput (needs sudo)..."
sudo mkdir -p "$(dirname "$rules")" "$(dirname "$module")"
sudo install -m 644 "$here/60-padmouse.rules" "$rules"
echo uinput | sudo tee "$module" >/dev/null
sudo modprobe uinput 2>/dev/null || true
sudo udevadm control --reload 2>/dev/null || true
sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput 2>/dev/null || true
sudo udevadm settle 2>/dev/null || true

echo
if [ -w /dev/uinput ]; then
    echo "Installed. It starts at every login; to start it now, open padmouse"
    echo "from your app menu or run: $bin"
else
    echo "Installed. Reboot to finish; padmouse then starts at login."
fi
