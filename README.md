# padmouse

Control your Linux desktop with an Xbox controller. Move the pointer with the
stick, click with the triggers, and turn it all off with one button combo when
you start a game.

- Works on Wayland and X11 and on any desktop, because it creates a virtual
  mouse and keyboard in the kernel instead of talking to the display server.
- A settings window for sensitivity, button mappings and your own combos.
- Updates itself from this repo's releases.
- No dependencies beyond Python 3.8+.

## Install

```sh
git clone https://github.com/mr4123/padmouse.git
cd padmouse
./install.sh
```

This installs to your home folder, adds an app menu entry, and starts padmouse
at login. It uses `sudo` once, for a udev rule that lets you create virtual input
devices. To remove everything, run `./install.sh --uninstall`.

Upgrading from 1.0.0, which has no updater: run `git pull` and `./install.sh`
again. Your config is kept.

## Controls

| Controller | Does |
| --- | --- |
| **View + Menu** | **Pause / resume desktop control** |
| View + Y | Show / hide the on-screen keyboard |
| Left stick | Move the pointer |
| Right stick | Scroll |
| Right trigger | Left click |
| Left trigger | Right click |
| Right stick press | Middle click |
| Left bumper (hold) | Slow, precise pointer |
| D-pad | Arrow keys |
| A / B / X / Y | Enter / Escape / Backspace / Space |

View and Menu are the two small buttons in the middle (Back and Start on an
Xbox 360 controller).

## Pausing for games

Press **View + Menu** together. The controller gives a long buzz when paused and
a short one when resumed. While paused, padmouse sends nothing and only watches
for the combo.

While desktop control is **on**, padmouse hides the controller from other
programs so they don't react to it as well. That means a game won't see the
controller until you pause. Set `grab = no` in the config to turn this off.

You can also pause from a terminal, a script or a keyboard shortcut:

```sh
padmouse pause     # also: resume, toggle, status, stop, keyboard
```

To do it automatically for a Steam game, set its launch options to:

```
~/.local/bin/padmouse pause; %command%; ~/.local/bin/padmouse resume
```

## On-screen keyboard

View + Y toggles whichever keyboard it finds, in this order: KDE Plasma
(Wayland), GNOME or Cinnamon, Squeekboard, Onboard, wvkbd, then Steam's.

**On KDE Plasma**, first choose a keyboard in *System Settings > Keyboard >
Virtual Keyboard*. If the list is empty, install `plasma-keyboard` or
`maliit-keyboard` from your distro. Plasma's own keyboard needs a Wayland
session; on X11, install Onboard.

**On GNOME**, this switches the accessibility keyboard on and off. While on, it
appears when you select a text field.

For anything else, set `command` under `[keyboard]` in the config.

## Configuration

Open **padmouse** from your app menu, or run `padmouse settings`. The settings
open in your web browser and changes apply right away. You can:

- adjust pointer speed, acceleration, deadzone, scrolling and trigger pull
- choose what every button does: a click, a key, or a shortcut like Ctrl+C
- add combos, such as View + A for Alt+Tab
- change the pause and on-screen keyboard combos
- start, pause and resume padmouse

Everything is stored in `~/.config/padmouse/config.ini`. You can also edit that
file by hand; its comments explain each option. Run `padmouse reload` afterwards.

## Updates

The settings window checks GitHub for a newer release each time it opens, and
installs it with one click. In a terminal, run `padmouse update`. padmouse never
goes online at any other time.

## Troubleshooting

**No access to /dev/uinput.** Reboot after installing. If that doesn't help,
your distro may not use logind or elogind, which grants the access. Put yourself
in the `input` group, change the rule in `/etc/udev/rules.d/60-padmouse.rules`
to the line below, and reboot:

```
KERNEL=="uinput", SUBSYSTEM=="misc", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"
```

**Controller not detected.** Run `padmouse` in a terminal; it logs each
controller it finds. The kernel has drivers for most Xbox controllers over USB
and Bluetooth. The Xbox Wireless Adapter dongle needs
[xone](https://github.com/dlundqvist/xone).

**The pointer moves twice as fast, or clicks double.** Steam has its own desktop
controls for controllers. Turn them off in Steam's controller settings, or quit
Steam.

**The pointer drifts.** Raise `deadzone` in the config.

**NixOS.** Skip `install.sh`. Set `hardware.uinput.enable = true`, add yourself
to the `uinput` group, and run `padmouse` from your session's autostart.

## Security

The udev rule lets programs run by the logged-in user create virtual input
devices, which means they can simulate typing and clicking. Steam installs the
same rule. The rule is removed when you uninstall.

The settings page is served by padmouse itself, only to your own computer and
only while it is open. Its address works once, so other users can't reuse it.
Updates are downloaded over HTTPS from this repo's releases.

## Tests

```sh
sudo python3 -m unittest discover tests
```

Root is needed for the end-to-end tests, which drive padmouse with a fake
controller. Stop any running copy first with `padmouse stop`. Without root, only the mapping tests
run.

## Releasing

Installed copies only see published releases, not commits. Raise `__version__`
in `padmouse`, push, then publish a release whose tag matches it:

```sh
gh release create v1.2.0 --title v1.2.0 --notes "What changed"
```

## License

[MIT](LICENSE)
