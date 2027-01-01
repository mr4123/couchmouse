# couchmouse

Control your Linux desktop with an Xbox controller. Move the pointer with the
stick, click with the triggers, and turn it all off with one button combo when
you start a game.

- Works on Wayland and X11 and on any desktop, because it creates a virtual
  mouse and keyboard in the kernel instead of talking to the display server.
- A settings window for sensitivity, button mappings and your own combos.
- Automations that pause it while a game or any other program is running.
- Updates itself from this repo's releases.
- Needs only Python 3.8+, plus PyQt6 for the settings window.

## Install

```sh
git clone https://github.com/mr4123/couchmouse.git
cd couchmouse
./install.sh
```

This installs to your home folder, adds an app menu entry, and starts couchmouse
at login. It uses `sudo` for a udev rule that lets you create virtual input
devices, and to install PyQt6 from your distro if you don't have it. If your
distro can't provide PyQt6, a private copy is downloaded into couchmouse's own
folder instead. To remove couchmouse, run `./install.sh --uninstall`.

Open **couchmouse** from your app menu, or run `couchmouse`, to start it and see
its settings. At login it starts in the background, without opening a window.

**Coming from padmouse?** That was this project's name before 1.2.0. Run
`git pull` and `./install.sh` in your old folder. It replaces padmouse and keeps
your config. padmouse 1.1.0 can't make this jump with its own updater.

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
a short one when resumed. While paused, couchmouse sends nothing and only watches
for the combo.

While desktop control is **on**, couchmouse hides the controller from other
programs so they don't react to it as well. That means a game won't see the
controller until you pause. Set `grab = no` in the config to turn this off.

You can also pause from a terminal, a script or a keyboard shortcut:

```sh
couchmouse pause     # also: resume, toggle, status, stop, keyboard
```

## Automations

couchmouse can pause by itself while a program is running. In the settings, go to
**Automations**, add one, and choose *Any Steam game* or a program from the list
of what's running now. When the program closes, control goes back to how it was.

An automation can also do the opposite and turn control on, for example while a
media player is open. If several apply at once, pausing wins. You can always
override an automation with View + Menu.

Programs are checked every two seconds. *Any Steam game* covers native and Proton
games started by Steam. For others, use the process name; `*` matches anything.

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

Open **couchmouse** from your app menu, or run `couchmouse`. Changes apply right
away. You can:

- adjust pointer speed, acceleration, deadzone, scrolling and trigger pull
- choose what every button does: a click, a key, or a shortcut like Ctrl+C
- add combos, such as View + A for Alt+Tab
- change the pause and on-screen keyboard combos
- set up automations
- start, pause and resume couchmouse

Everything is stored in `~/.config/couchmouse/config.ini`. You can also edit that
file by hand; its comments explain each option. Run `couchmouse reload` afterwards.

## Updates

The settings window checks GitHub for a newer release each time it opens, and
installs it with one click. In a terminal, run `couchmouse update`. couchmouse never
goes online at any other time.

## Troubleshooting

**No access to /dev/uinput.** Reboot after installing. If that doesn't help,
your distro may not use logind or elogind, which grants the access. Use a group
of its own instead: run `sudo groupadd couchmouse` and
`sudo usermod -aG couchmouse $USER`, put these lines in
`/etc/udev/rules.d/61-couchmouse-group.rules`, and reboot:

```
KERNEL=="uinput", SUBSYSTEM=="misc", GROUP="couchmouse", MODE="0660", OPTIONS+="static_node=uinput"
KERNEL=="event*", SUBSYSTEM=="input", ENV{ID_INPUT_JOYSTICK}=="1", GROUP="couchmouse", MODE="0660"
```

Don't add yourself to the `input` group, as some guides suggest. That lets every
program you run record everything typed on your keyboard.

**Controller not detected.** Run `couchmouse stop`, then `couchmouse run` in a
terminal; it logs each controller it finds. The kernel has drivers for most Xbox controllers over USB
and Bluetooth. The Xbox Wireless Adapter dongle needs
[xone](https://github.com/dlundqvist/xone).

**The pointer moves twice as fast, or clicks double.** Steam has its own desktop
controls for controllers. Turn them off in Steam's controller settings, or quit
Steam.

**The pointer drifts.** Raise `deadzone` in the config.

**The settings window doesn't open.** Run `couchmouse settings` in a terminal to
see why. If PyQt6 is missing, run `./install.sh` again or install it from your
distro: `python3-pyqt6` on Debian, Ubuntu and Fedora, `python-pyqt6` on Arch.

**NixOS.** Skip `install.sh`. Set `hardware.uinput.enable = true`, add yourself
to the `uinput` group, and run `couchmouse run` from your session's autostart.

## Security

- **Simulated input.** The udev rule lets programs run by the logged-in user
  create virtual input devices, so any of them can simulate typing and clicking,
  not only couchmouse. Steam installs the same rule. Uninstalling removes it.
- **No special privileges.** couchmouse runs as your normal user and never reads
  your keyboard. Only `install.sh` uses `sudo`.
- **Other users.** Control stops when you log out or switch to another user, and
  other users' programs can't trigger your automations.
- **Updates** come over HTTPS from this repo's releases, which are tracked by
  GitHub's permanent repo number, so nobody can take them over by claiming an
  old name. Releases aren't signed: whoever controls the GitHub account controls
  the updates.
- **Network.** couchmouse goes online only to check for and download updates.
- **The on-screen keyboard command** in the config runs in a shell. Don't copy a
  config from someone you don't trust.

## Tests

```sh
sudo python3 -m unittest discover tests
```

Root is needed for the end-to-end tests, which drive couchmouse with a fake
controller. Stop any running copy first with `couchmouse stop`. The settings
window tests need PyQt6 but no display. Tests that can't run are skipped.

## Releasing

Installed copies only see published releases, not commits. Raise `__version__`
in `couchmouse`, push, then publish a release whose tag matches it:

```sh
gh release create v1.3.0 --title v1.3.0 --notes "What changed"
```

## License

[MIT](LICENSE)
