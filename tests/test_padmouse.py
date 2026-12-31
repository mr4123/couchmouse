"""Run with: python3 -m unittest discover tests

The mapping tests run anywhere. The end-to-end tests drive the real program
with a fake uinput controller, and need Linux with access to /dev/uinput and
/dev/input (run them as root).
"""

import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
import select
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.dont_write_bytecode = True
PROGRAM = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "padmouse")
loader = importlib.machinery.SourceFileLoader("padmouse", PROGRAM)
spec = importlib.util.spec_from_loader("padmouse", loader)
pm = importlib.util.module_from_spec(spec)
loader.exec_module(pm)

LEFT, RIGHT = 0x110, 0x111


class FakeOutput:
    def __init__(self):
        self.events = []

    def key(self, code, pressed):
        self.events.append((code, pressed))

    def rel(self, *events):
        self.events += [event for event in events if event[1]]


class FakePad:
    left_axes, right_axes = "left", "right"

    def __init__(self):
        self.held = set()
        self.sticks = {"left": (0.0, 0.0), "right": (0.0, 0.0)}

    def stick(self, axes, deadzone):
        return self.sticks[axes]


class MapperTest(unittest.TestCase):
    def setUp(self):
        self.output, self.pad, self.calls = FakeOutput(), FakePad(), []
        self.mapper = pm.Mapper(pm.Config(), self.output, self.calls.append,
                                lambda: self.calls.append("keyboard"))

    def press(self, *names):
        for name in names:
            self.pad.held.add(name)
            self.mapper.button(self.pad, name, True)

    def lift(self, *names):
        for name in names:
            self.pad.held.discard(name)
            self.mapper.button(self.pad, name, False)

    def test_triggers_click(self):
        self.press("rt")
        self.lift("rt")
        self.press("lt")
        self.lift("lt")
        self.assertEqual(self.output.events,
                         [(LEFT, True), (LEFT, False), (RIGHT, True), (RIGHT, False)])

    def test_pause_works_in_either_order_and_silences_everything(self):
        for order in (("view", "menu"), ("menu", "view")):
            self.press(*order)
            self.lift(*order)
            self.assertTrue(self.mapper.paused)
            self.pad.sticks["left"] = (1.0, 0.0)
            self.press("rt", "a", "view", "y")
            self.lift("rt", "a", "view", "y")
            self.mapper.tick([self.pad], 0.01)
            self.assertFalse(self.mapper.moving([self.pad]))
            self.assertEqual(self.output.events, [])
            self.press(*order)
            self.lift(*order)
            self.assertFalse(self.mapper.paused)
        self.assertEqual(self.calls, [True, False, True, False])

    def test_pausing_releases_held_click(self):
        self.press("rt", "view", "menu")
        self.assertEqual(self.output.events, [(LEFT, True), (LEFT, False)])
        self.lift("rt")
        self.assertEqual(len(self.output.events), 2)

    def test_keyboard_combo_does_not_type(self):
        self.press("view", "y")
        self.assertEqual(self.calls, ["keyboard"])
        self.assertEqual(self.output.events, [])

    def test_custom_combo_replaces_the_single_button_action(self):
        self.mapper.config = pm.Config("[buttons]\nlb+a = alt+tab\nlb+a+b = f5\n")
        self.press("lb", "a")
        self.lift("a")
        self.assertEqual(self.output.events, [(56, True), (15, True), (15, False), (56, False)])
        self.output.events.clear()
        self.press("a", "b")  # the longer combo wins, and lets go of the shorter
        self.lift("b", "a", "lb")
        self.assertEqual(self.output.events[-2:], [(63, True), (63, False)])
        self.assertEqual(self.mapper.active, {})
        self.output.events.clear()
        self.mapper.set_paused(True)
        self.press("lb", "a")
        self.assertEqual(self.output.events, [])

    def test_slow_movement_accumulates(self):
        self.pad.sticks["left"] = (0.1, 0.0)
        for _ in range(200):
            self.mapper.tick([self.pad], 0.005)
        moved = sum(value for _, value in self.output.events)
        self.assertAlmostEqual(moved, 15, delta=1)  # 1500 * 0.1^2

    def test_precision_slows_pointer(self):
        self.pad.sticks["left"] = (0.0, 1.0)
        self.press("lb")
        self.mapper.tick([self.pad], 0.1)
        self.assertEqual(self.output.events, [(pm.REL_Y, 45)])

    def test_scroll_up_is_positive_and_sends_whole_notches(self):
        self.pad.sticks["right"] = (0.0, -1.0)
        for _ in range(10):
            self.mapper.tick([self.pad], 0.02)
        total = {}
        for code, value in self.output.events:
            total[code] = total.get(code, 0) + value
        self.assertEqual(total, {pm.REL_WHEEL_HI_RES: 360, pm.REL_WHEEL: 3})


class ConfigTest(unittest.TestCase):
    def test_overrides_keep_other_defaults(self):
        config = pm.Config("[buttons]\nx = ctrl+c  # copy\nrb = none\n[combos]\ntoggle = l3+r3\n")
        self.assertEqual(config.buttons["x"], (29, 46))
        self.assertEqual(config.buttons["rb"], ())
        self.assertEqual(config.buttons["rt"], (LEFT,))
        self.assertEqual(config.combos["toggle"], {"l3", "r3"})

    def test_mistakes_are_reported(self):
        for text in ("[buttons]\nq = enter", "[buttons]\na = bogus",
                     "[combos]\ntoggle = view+z", "[pointer]\nspeed = fast",
                     "[pointer]\ndeadzone = 1", "[pointer]\nspeed = nan", "nonsense",
                     "[buttons]\nview+menu = a", "[buttons]\na+b = x\nb+a = y",
                     "[buttons]\na+a = x", "[combos]\nkeyboard = menu+view"):
            with self.subTest(text), self.assertRaises(pm.ConfigError):
                pm.Config(text)


    def test_edit_keeps_comments_and_layout(self):
        text = ("# mine\n[pointer]\nspeed = 900  # just right\n\n[buttons]\n"
                "a = enter\nview+a = alt+tab\nview+b = f5\n\n[general]\ngrab = no\n")
        result = pm.edit_config(text, {
            "pointer": {"speed": "1200", "curve": "3", "deadzone": "0.15"},
            "buttons": {"a": "tab", "view+b": "f5", "lb+x": "ctrl+c"},
            "keyboard": {"command": "my-osk --toggle"}})
        self.assertEqual(result, (
            "# mine\n[pointer]\nspeed = 1200  # just right\ncurve = 3\n\n[buttons]\n"
            "a = tab\nview+b = f5\nlb+x = ctrl+c\n\n[general]\ngrab = no\n"
            "\n[keyboard]\ncommand = my-osk --toggle\n"))
        raw = pm.Config(pm.DEFAULT_CONFIG).raw
        self.assertEqual(pm.edit_config(pm.DEFAULT_CONFIG, raw), pm.DEFAULT_CONFIG)

    def test_edit_rejects_bad_values(self):
        for wanted in ({"pointer": {"speed": "fast"}}, {"pointer": {"bogus": "1"}},
                       {"bogus": {"a": "1"}}, {"keyboard": {"command": "x\n[general]"}},
                       {"keyboard": {"command": "x # y"}}, {"pointer": {"speed": 5}}):
            with self.subTest(wanted), self.assertRaises(pm.ConfigError):
                pm.edit_config(pm.DEFAULT_CONFIG, wanted)


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        environ = mock.patch.dict(os.environ, XDG_RUNTIME_DIR=self.folder.name)
        environ.start()
        self.addCleanup(environ.stop)
        self.path = self.folder.name + "/config.ini"
        self.server = pm.SettingsServer(self.path)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.05,))
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def post(self, name, data=None, key="", host=None):
        request = urllib.request.Request(
            "http://%s/api/%s" % (self.server.host, name), json.dumps(data or {}).encode(),
            {"X-Key": key, "Host": host or self.server.host})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    def test_only_the_page_with_the_token_gets_in(self):
        token = self.server.token
        self.assertEqual(self.post("load")[0], 403)
        self.assertEqual(self.post("load", key=token)[0], 403)
        status, answer = self.post("claim", {"token": token})
        self.assertEqual(status, 200)
        self.assertEqual(self.post("load", key=answer["key"])[0], 200)
        self.assertEqual(self.post("load", key=answer["key"], host="evil.example")[0], 404)
        self.assertEqual(self.post("claim", {"token": token})[0], 403, "token works once")
        self.assertEqual(self.post("nothing", key=answer["key"])[0], 404)

    def test_save_validates_and_reset_backs_up(self):
        key = self.server.key
        config = self.post("load", key=key)[1]["config"]
        config["pointer"]["speed"] = "777"
        config["buttons"]["view+a"] = "alt+tab"
        self.assertEqual(self.post("save", {"config": config}, key)[0], 200)
        saved = pm.load_config(self.path)
        self.assertEqual(saved.speed, 777)
        self.assertEqual(saved.mappings, {frozenset(("view", "a")): (56, 15)})
        config["pointer"]["speed"] = "-1"
        self.assertEqual(self.post("save", {"config": config}, key)[0], 400)
        self.assertEqual(pm.load_config(self.path).speed, 777)
        self.assertEqual(self.post("reset", key=key)[1]["config"]["pointer"]["speed"], "1500")
        self.assertEqual(pm.load_config(self.path + ".bak").speed, 777)

    def test_broken_file_is_reported_and_replaced_on_save(self):
        with open(self.path, "w") as file:
            file.write("[pointer]\nspeed = fast\n")
        key = self.server.key
        answer = self.post("load", key=key)[1]
        self.assertIn("fast", answer["problem"])
        self.assertEqual(self.post("save", {"config": answer["config"]}, key)[0], 200)
        self.assertEqual(pm.load_config(self.path).speed, 1500)
        self.assertTrue(os.path.exists(self.path + ".bak"))


class UpdateTest(unittest.TestCase):
    """Updates against stand-ins for GitHub's answers."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.marker = self.folder.name + "/installed"
        self.answers = {}
        self.tag("v99.1.0", 'touch "%s"' % self.marker)
        for name, value in (("download", lambda url: self.answers[url]),
                            ("HERE", "/installed"), ("data_folder", lambda: "/installed")):
            patch = mock.patch.object(pm, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def tag(self, tag, installer, version="99.1.0", extra=()):
        self.answers[pm.LATEST_URL] = json.dumps({"tag_name": tag, "body": "News"}).encode()
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as tar:
            for name, content in (("padmouse", '__version__ = "%s"\n' % version),
                                  ("install.sh", installer)) + tuple(extra):
                info = tarfile.TarInfo("padmouse-99/" + name)
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content.encode()))
        self.answers[pm.ARCHIVE_URL % tag] = data.getvalue()

    def test_only_newer_versions_are_offered(self):
        self.assertEqual(pm.check_update(), {"version": "99.1.0", "tag": "v99.1.0", "notes": "News"})
        for tag in ("v0.9", "v" + pm.__version__):
            self.tag(tag, "")
            self.assertIsNone(pm.check_update())
        self.tag("v2/../../x", "")
        with self.assertRaises(pm.UpdateError):
            pm.check_update()

    def test_install_runs_the_installer(self):
        pm.install_update(pm.check_update())
        self.assertTrue(os.path.exists(self.marker))

    def test_failures_are_reported(self):
        self.tag("v99.1.0", "echo no password; exit 1")
        with self.assertRaisesRegex(pm.UpdateError, "no password"):
            pm.install_update(pm.check_update())
        self.tag("v99.1.0", 'touch "%s"' % self.marker, version="1.0.0")
        with self.assertRaisesRegex(pm.UpdateError, "nothing was changed"):
            pm.install_update(pm.check_update())
        self.answers[pm.ARCHIVE_URL % "v99.1.0"] = b"junk"
        with self.assertRaisesRegex(pm.UpdateError, "damaged"):
            pm.install_update(pm.check_update())
        with mock.patch.object(pm, "HERE", "/some/checkout"):
            with self.assertRaisesRegex(pm.UpdateError, "git pull"):
                pm.install_update(pm.check_update())
        self.assertFalse(os.path.exists(self.marker))

    def test_archive_cannot_write_outside_its_folder(self):
        name = "escaped-%d" % os.getpid()
        self.tag("v99.1.0", "true", extra=[("../../" + name, "x")])
        pm.install_update(pm.check_update())
        self.assertFalse(os.path.exists(os.path.join(tempfile.gettempdir(), name)))


class FakeController:
    """A uinput device shaped like an Xbox controller, with rumble."""

    USB = dict(right=(3, 4), triggers=(2, 5), sticks=(-32768, 32767), top=255)
    BLUETOOTH = dict(right=(2, 5), triggers=(10, 9), sticks=(0, 65535), top=1023)

    def __init__(self, layout, name=b"Fake Xbox Controller"):
        self.layout = layout
        self.fd = os.open("/dev/uinput", os.O_RDWR | os.O_NONBLOCK)
        for kind in (pm.EV_KEY, pm.EV_ABS, pm.EV_FF):
            fcntl.ioctl(self.fd, pm.UI_SET_EVBIT, kind)
        for code in (0x130, 0x131, 0x133, 0x134, 0x136, 0x137, 0x13A, 0x13B, 0x13C, 0x13D, 0x13E):
            fcntl.ioctl(self.fd, pm.UI_SET_KEYBIT, code)
        fcntl.ioctl(self.fd, pm._iow("U", 107, 4), pm.FF_RUMBLE)
        axes = {axis: layout["sticks"] for axis in (0, 1) + layout["right"]}
        axes.update({axis: (0, layout["top"]) for axis in layout["triggers"]})
        axes.update({0x10: (-1, 1), 0x11: (-1, 1)})
        for axis, (low, high) in axes.items():
            fcntl.ioctl(self.fd, pm._iow("U", 103, 4), axis)
            start = (low + high) // 2 if axis not in layout["triggers"] else 0
            fcntl.ioctl(self.fd, pm._iow("U", 4, 28),
                        struct.pack("@H2x6i", axis, start, low, high, 0, 0, 0))
        fcntl.ioctl(self.fd, pm.UI_DEV_SETUP,
                    struct.pack("@4H80sI", 3, 0x045E, 0x028E, 1, name, 16))
        fcntl.ioctl(self.fd, pm.UI_DEV_CREATE)
        self.uploads, self.played, self.open = [], [], True
        self.thread = threading.Thread(target=self._force_feedback)
        self.thread.start()

    def _force_feedback(self):
        """Act as the driver side of rumble, or the kernel waits on us."""
        size = struct.calcsize("P") == 8 and 104 or 96
        while self.open:
            if not select.select([self.fd], [], [], 0.1)[0]:
                continue
            _, _, kind, code, value = pm.EVENT.unpack(os.read(self.fd, pm.EVENT.size))
            if kind == pm.EV_FF:
                self.played.append((code, value))
            elif kind == 0x0101:  # EV_UINPUT; code 1 = upload, 2 = erase
                data = bytearray(size if code == 1 else 12)
                struct.pack_into("@I", data, 0, value)
                begin = 200 if code == 1 else 202
                fcntl.ioctl(self.fd, pm._ioc(3, "U", begin, len(data)), data)
                if code == 1:
                    effect = data[8:]
                    self.uploads.append((struct.unpack_from("@Hh", effect),
                                         struct.unpack_from("@H", effect, 10)[0],
                                         struct.unpack_from("@HH", effect, 16)))
                fcntl.ioctl(self.fd, pm._iow("U", begin + 1, len(data)), data)

    def send(self, kind, code, value):
        os.write(self.fd, pm.EVENT.pack(0, 0, kind, code, value)
                 + pm.EVENT.pack(0, 0, pm.EV_SYN, 0, 0))

    def key(self, *codes, value):
        for code in codes:
            self.send(pm.EV_KEY, code, value)

    def stick(self, axis, position):
        low, high = self.layout["sticks"]
        self.send(pm.EV_ABS, axis, round(low + (position + 1) / 2 * (high - low)))

    def trigger(self, index, amount):
        self.send(pm.EV_ABS, self.layout["triggers"][index], round(amount * self.layout["top"]))

    def close(self):
        if self.open:
            self.open = False
            self.thread.join()
            os.close(self.fd)


class Listener:
    """Reads an input device by name, as a desktop or a game would."""

    def __init__(self, name):
        deadline = time.time() + 10
        while time.time() < deadline:
            for node in os.listdir("/dev/input"):
                if node.startswith("event"):
                    try:
                        self.fd = os.open("/dev/input/" + node, os.O_RDONLY | os.O_NONBLOCK)
                    except OSError:
                        continue
                    label = fcntl.ioctl(self.fd, pm._ior("E", 6, 256), bytes(256))
                    if label.split(b"\0")[0] == name:
                        return
                    os.close(self.fd)
            time.sleep(0.05)
        raise AssertionError("device %s did not appear" % name)

    def events(self, wait=0.3):
        """Collect events for a while, draining so the kernel buffer can't overflow."""
        found, deadline = [], time.monotonic() + wait
        while True:
            left = deadline - time.monotonic()
            if not select.select([self.fd], [], [], max(0, left))[0] or left <= 0:
                return found
            data = os.read(self.fd, pm.EVENT.size * 256)
            assert (pm.EV_SYN, pm.SYN_DROPPED) not in [
                e[2:4] for e in pm.EVENT.iter_unpack(data)], "test listener overflowed"
            found += [e[2:] for e in pm.EVENT.iter_unpack(data)
                      if e[2] not in (pm.EV_SYN, pm.EV_FF)]  # rumble is echoed too


@unittest.skipUnless(os.access("/dev/uinput", os.W_OK) and os.path.isdir("/dev/input"),
                     "needs access to /dev/uinput")
class EndToEndTest(unittest.TestCase):
    layout = FakeController.USB

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.env = dict(os.environ, XDG_RUNTIME_DIR=self.folder.name,
                        XDG_CONFIG_HOME=self.folder.name)
        os.makedirs(self.folder.name + "/padmouse")
        with open(self.folder.name + "/padmouse/config.ini", "w") as file:
            file.write("[keyboard]\ncommand = touch %s/osk\n" % self.folder.name)
        self.pad = FakeController(self.layout)
        self.game = Listener(b"Fake Xbox Controller")
        self.daemon = subprocess.Popen([sys.executable, PROGRAM], env=self.env,
                                       stderr=subprocess.PIPE, text=True)
        self.mouse = Listener(b"padmouse mouse")
        self.keyboard = Listener(b"padmouse keyboard")
        while "connected" not in self.daemon.stderr.readline():
            self.assertIsNone(self.daemon.poll())
        time.sleep(0.2)

    def tearDown(self):
        self.daemon.terminate()
        self.daemon.communicate(timeout=5)
        self.pad.close()
        for listener in (self.game, self.mouse, self.keyboard):
            os.close(listener.fd)
        self.folder.cleanup()

    def command(self, name):
        return subprocess.run([sys.executable, PROGRAM, name], env=self.env,
                              stdout=subprocess.PIPE, text=True).stdout.strip()

    def toggle(self):
        self.pad.key(0x13A, 0x13B, value=1)
        self.pad.key(0x13A, 0x13B, value=0)
        time.sleep(0.1)

    def test_pointer_clicks_keys_and_scroll(self):
        self.pad.stick(0, 1.0)
        moves = self.mouse.events(0.5)
        self.pad.stick(0, 0.0)
        self.assertEqual({(kind, code) for kind, code, _ in moves}, {(pm.EV_REL, pm.REL_X)})
        self.assertAlmostEqual(sum(m[2] for m in moves), 750, delta=150)
        self.mouse.events()

        for index, code in ((1, LEFT), (0, RIGHT)):
            self.pad.trigger(index, 1)
            self.assertEqual(self.mouse.events(), [(pm.EV_KEY, code, 1)])
            self.pad.trigger(index, 0)
            self.assertEqual(self.mouse.events(), [(pm.EV_KEY, code, 0)])

        self.pad.stick(self.layout["right"][1], -1.0)
        scroll = self.mouse.events()
        self.pad.stick(self.layout["right"][1], 0.0)
        self.assertTrue(any(c == pm.REL_WHEEL and v > 0 for _, c, v in scroll))
        self.assertEqual({c for _, c, _ in scroll}, {pm.REL_WHEEL, pm.REL_WHEEL_HI_RES})

        self.pad.key(0x130, value=1)
        self.pad.key(0x130, value=0)
        self.pad.send(pm.EV_ABS, 0x11, -1)
        self.pad.send(pm.EV_ABS, 0x11, 0)
        self.assertEqual(self.keyboard.events(),
                         [(1, 28, 1), (1, 28, 0), (1, 103, 1), (1, 103, 0)])

    def test_pause_hands_controller_to_game_and_back(self):
        self.pad.key(0x130, value=1)
        self.pad.key(0x130, value=0)
        self.assertEqual(self.game.events(), [], "controller should be hidden while active")
        self.toggle()
        self.assertEqual(self.command("status"), "paused")
        self.game.events(), self.keyboard.events()

        self.pad.key(0x130, value=1)
        self.pad.key(0x130, value=0)
        self.pad.trigger(1, 1)
        self.pad.trigger(1, 0)
        self.assertEqual([e[:2] for e in self.game.events()],
                         [(1, 0x130)] * 2 + [(3, self.layout["triggers"][1])] * 2)
        self.assertEqual(self.mouse.events() + self.keyboard.events(), [])

        self.toggle()
        self.assertEqual(self.command("status"), "active")
        self.game.events()
        self.pad.trigger(1, 1)
        self.pad.trigger(1, 0)
        self.assertEqual(self.game.events(), [])
        self.assertEqual(self.mouse.events(), [(1, LEFT, 1), (1, LEFT, 0)])

    def test_rumble_confirms_toggle(self):
        self.assertEqual([(u[0][0], u[1], u[2]) for u in self.pad.uploads],
                         [(pm.FF_RUMBLE, 450, (0xC000, 0xC000)),
                          (pm.FF_RUMBLE, 150, (0x8000, 0x8000))])
        self.toggle()
        self.toggle()
        time.sleep(0.2)
        self.assertEqual(self.pad.played, [(0, 1), (1, 1)])

    def test_keyboard_combo_and_commands(self):
        self.pad.key(0x13A, 0x134, value=1)
        self.pad.key(0x13A, 0x134, value=0)
        self.assertEqual(self.keyboard.events(), [])
        self.assertTrue(os.path.exists(self.folder.name + "/osk"))
        for command, state in (("pause", "paused"), ("pause", "paused"),
                               ("resume", "active"), ("toggle", "paused")):
            self.command(command)
            time.sleep(0.2)
            self.assertEqual(self.command("status"), state)
        self.command("stop")
        self.assertEqual(self.daemon.wait(5), 0)
        self.assertEqual(self.command("status"), "not running")

    def test_reload_applies_new_settings_without_dropping_a_held_click(self):
        self.pad.trigger(1, 1)
        self.assertEqual(self.mouse.events(), [(1, LEFT, 1)])
        with open(self.folder.name + "/padmouse/config.ini", "w") as file:
            file.write("[buttons]\nview+a = alt+tab\na = f5\n")
        self.command("reload")
        self.assertEqual(self.mouse.events(), [])
        self.pad.trigger(1, 0)
        self.assertEqual(self.mouse.events(), [(1, LEFT, 0)])
        self.pad.key(0x130, value=1)
        self.pad.key(0x130, value=0)
        self.pad.key(0x13A, 0x130, value=1)
        self.pad.key(0x130, 0x13A, value=0)
        self.assertEqual([e[1:] for e in self.keyboard.events()],
                         [(63, 1), (63, 0), (56, 1), (15, 1), (15, 0), (56, 0)])
        with open(self.folder.name + "/padmouse/config.ini", "w") as file:
            file.write("broken")
        self.command("reload")
        time.sleep(0.2)
        self.assertEqual(self.command("status"), "active")

    def test_unplug_releases_click_and_replug_reconnects(self):
        self.pad.trigger(1, 1)
        self.assertEqual(self.mouse.events(), [(1, LEFT, 1)])
        self.pad.close()
        self.assertEqual(self.mouse.events(), [(1, LEFT, 0)])
        self.pad = FakeController(self.layout)
        time.sleep(2.5)
        self.pad.trigger(1, 1)
        self.assertEqual(self.mouse.events(), [(1, LEFT, 1)])


class BluetoothEndToEndTest(EndToEndTest):
    layout = FakeController.BLUETOOTH


if __name__ == "__main__":
    unittest.main()
