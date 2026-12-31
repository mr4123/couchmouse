# padmouse

Control your Linux desktop with an Xbox controller. Move the pointer with the
stick, click with the triggers, and turn it all off with one button combo when
you start a game.

- Works on Wayland and X11 and on any desktop, because it creates a virtual
  mouse and keyboard in the kernel instead of talking to the display server.
- One Python file with no dependencies beyond Python 3.8+.

## Install

```sh
git clone https://github.com/mr4123/padmouse.git
cd padmouse
./install.sh
```

This installs to `~/.local/bin`, adds an app menu entry, and starts padmouse at
login. It uses `sudo` once, for a udev rule that lets you create virtual input
devices. To remove everything, run `./install.sh --uninstall`.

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

Edit `~/.config/padmouse/config.ini`, created on first run, then restart
padmouse:

```sh
padmouse stop; setsid -f padmouse
```

You can change the speed, deadzone, both combos, and what every button does.
The comments in the file explain each option.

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

## Tests

```sh
sudo python3 -m unittest discover tests
```

Root is needed for the end-to-end tests, which drive padmouse with a fake
controller. Stop any running copy first with `padmouse stop`. Without root, only the mapping tests
run.

## License

[MIT](LICENSE)
