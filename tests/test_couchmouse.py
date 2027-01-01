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
from unittest import mock

sys.dont_write_bytecode = True
PROGRAM = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "couchmouse")
loader = importlib.machinery.SourceFileLoader("couchmouse", PROGRAM)
spec = importlib.util.spec_from_loader("couchmouse", loader)
cm = importlib.util.module_from_spec(spec)
loader.exec_module(cm)

LEFT, RIGHT = 0x110, 0x111


def start_as(name):
    """Start a harmless process that goes by another name."""
    return subprocess.Popen([name, "-c", "import time; time.sleep(30)"],
                            executable=sys.executable, stderr=subprocess.DEVNULL)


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
        self.mapper = cm.Mapper(cm.Config(), self.output, self.calls.append,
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
        self.mapper.config = cm.Config("[buttons]\nlb+a = alt+tab\nlb+a+b = f5\n")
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
        self.assertEqual(self.output.events, [(cm.REL_Y, 45)])

    def test_scroll_up_is_positive_and_sends_whole_notches(self):
        self.pad.sticks["right"] = (0.0, -1.0)
        for _ in range(10):
            self.mapper.tick([self.pad], 0.02)
        total = {}
        for code, value in self.output.events:
            total[code] = total.get(code, 0) + value
        self.assertEqual(total, {cm.REL_WHEEL_HI_RES: 360, cm.REL_WHEEL: 3})


class ConfigTest(unittest.TestCase):
    def test_overrides_keep_other_defaults(self):
        config = cm.Config("[buttons]\nx = ctrl+c  # copy\nrb = none\n[combos]\ntoggle = l3+r3\n")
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
            with self.subTest(text), self.assertRaises(cm.ConfigError):
                cm.Config(text)


    def test_edit_keeps_comments_and_layout(self):
        text = ("# mine\n[pointer]\nspeed = 900  # just right\n\n[buttons]\n"
                "a = enter\nview+a = alt+tab\nview+b = f5\n\n[general]\ngrab = no\n")
        result = cm.edit_config(text, {
            "pointer": {"speed": "1200", "curve": "3", "deadzone": "0.15"},
            "buttons": {"a": "tab", "view+b": "f5", "lb+x": "ctrl+c"},
            "keyboard": {"command": "my-osk --toggle"}})
        self.assertEqual(result, (
            "# mine\n[pointer]\nspeed = 1200  # just right\ncurve = 3\n\n[buttons]\n"
            "a = tab\nview+b = f5\nlb+x = ctrl+c\n\n[general]\ngrab = no\n"
            "\n[keyboard]\ncommand = my-osk --toggle\n"))
        raw = cm.Config(cm.DEFAULT_CONFIG).raw
        self.assertEqual(cm.edit_config(cm.DEFAULT_CONFIG, raw), cm.DEFAULT_CONFIG)

    def test_edit_rejects_bad_values(self):
        for wanted in ({"pointer": {"speed": "fast"}}, {"pointer": {"bogus": "1"}},
                       {"bogus": {"a": "1"}}, {"keyboard": {"command": "x\n[general]"}},
                       {"keyboard": {"command": "x # y"}}, {"pointer": {"speed": 5}}):
            with self.subTest(wanted), self.assertRaises(cm.ConfigError):
                cm.edit_config(cm.DEFAULT_CONFIG, wanted)


    def test_edit_adds_and_removes_automations(self):
        text = cm.edit_config(cm.DEFAULT_CONFIG, {"automations": {"my game.exe": "pause"}})
        self.assertEqual(cm.Config(text).automations, {"my game.exe": "pause"})
        text = cm.edit_config(text, {"automations": {"kodi": "resume"}})
        self.assertEqual(cm.Config(text).automations, {"kodi": "resume"})
        text = cm.edit_config(text, {"automations": {}})
        self.assertEqual(text, cm.DEFAULT_CONFIG)
        with self.assertRaises(cm.ConfigError):
            cm.edit_config(text, {"automations": {"kodi": "explode"}})


class AutomationTest(unittest.TestCase):
    def find(self, rules, *processes):
        return cm.find_automation(rules, [(1, set(names), "") for names in processes])

    def test_matching(self):
        self.assertIsNone(self.find({"kodi": "pause"}, ["kodi-helper"], ["bash"]))
        self.assertEqual(self.find({"kodi": "pause"}, ["bash"], ["kodi"]), ("kodi", "pause"))
        self.assertEqual(self.find({"steam_app_*": "pause"}, ["steam_app_220"]),
                         ("steam_app_*", "pause"))
        # The kernel cuts names to 15 characters.
        self.assertEqual(self.find({"averylonggamename": "pause"}, ["averylonggamena"]),
                         ("averylonggamename", "pause"))
        self.assertEqual(self.find({"a.c": "pause"}, ["abc"]), None)

    def test_pause_wins(self):
        rules = {"kodi": "resume", "steam-game": "pause"}
        self.assertEqual(self.find(rules, ["kodi"], ["steam-game"]), ("steam-game", "pause"))
        self.assertEqual(self.find(rules, ["kodi"]), ("kodi", "resume"))

    @unittest.skipUnless(sys.platform.startswith("linux"), "needs /proc")
    def test_real_processes(self):
        for name, expected, label in (
                ("Z:\\Games\\Some Long Name.exe", "some long name.exe", "Some Long Name.exe"),
                ("/x/reaper", "reaper", None),
                ("other", os.path.basename(os.path.realpath(sys.executable)), None)):
            process = start_as(name)
            try:
                time.sleep(0.1)
                found = {pid: (names, text) for pid, names, text in cm.list_processes()}
                self.assertIn(expected, found[process.pid][0])
                if label:
                    self.assertEqual(found[process.pid][1], label)
            finally:
                process.kill()
                process.wait()
        # Same command line as Steam's wrapper.
        process = subprocess.Popen(["/x/reaper", "SteamLaunch", "AppId=220"],
                                   executable=sys.executable, stdin=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, cwd=self.steam_folder())
        try:
            time.sleep(0.3)
            self.assertIn(process.pid, [pid for pid, names, _ in cm.list_processes()
                                        if cm.STEAM_GAME in names])
        finally:
            process.kill()
            process.communicate()

    @unittest.skipUnless(sys.platform.startswith("linux") and os.getuid() == 0, "needs root")
    def test_other_users_are_ignored(self):
        process = subprocess.Popen(["/bin/sleep", "9"], preexec_fn=lambda: os.setuid(1234))
        try:
            time.sleep(0.1)
            self.assertNotIn(process.pid, [pid for pid, _, _ in cm.list_processes()])
        finally:
            process.kill()
            process.wait()

    def steam_folder(self):
        """A folder where "SteamLaunch" is a script, for Python to run."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with open(folder.name + "/SteamLaunch", "w") as file:
            file.write("import time; time.sleep(9)")
        return folder.name


class SaveTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = self.folder.name + "/config.ini"

    def test_reset_keeps_a_backup(self):
        cm.save_config(self.path, {"pointer": {"speed": "777"}})
        self.assertEqual(cm.load_config(self.path).speed, 777)
        cm.reset_config(self.path)
        self.assertEqual(cm.load_config(self.path).speed, 1500)
        self.assertEqual(cm.load_config(self.path + ".bak").speed, 777)

    def test_private_config_stays_private(self):
        cm.reset_config(self.path)
        os.chmod(self.path, 0o600)
        cm.save_config(self.path, {"pointer": {"speed": "777"}})
        cm.reset_config(self.path)
        for path in (self.path, self.path + ".bak"):
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_broken_file_is_replaced_but_kept(self):
        with open(self.path, "w") as file:
            file.write("[pointer]\nspeed = fast\n")
        cm.save_config(self.path, {"pointer": {"speed": "800"}})
        self.assertEqual(cm.load_config(self.path).speed, 800)
        with open(self.path + ".bak") as file:
            self.assertIn("fast", file.read())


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
            patch = mock.patch.object(cm, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def tag(self, tag, installer, version="99.1.0", extra=()):
        self.answers[cm.LATEST_URL] = json.dumps({"tag_name": tag, "body": "News"}).encode()
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as tar:
            for name, content in (("couchmouse", '__version__ = "%s"\n' % version),
                                  ("install.sh", installer)) + tuple(extra):
                info = tarfile.TarInfo("couchmouse-99/" + name)
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content.encode()))
        self.answers[cm.ARCHIVE_URL % tag] = data.getvalue()

    def test_only_newer_versions_are_offered(self):
        self.assertEqual(cm.check_update(), {"version": "99.1.0", "tag": "v99.1.0", "notes": "News"})
        for tag in ("v0.9", "v" + cm.__version__):
            self.tag(tag, "")
            self.assertIsNone(cm.check_update())
        self.tag("v2/../../x", "")
        with self.assertRaises(cm.UpdateError):
            cm.check_update()

    def test_install_runs_the_installer(self):
        cm.install_update(cm.check_update())
        self.assertTrue(os.path.exists(self.marker))

    def test_failures_are_reported(self):
        self.tag("v99.1.0", "echo no password; exit 1")
        with self.assertRaisesRegex(cm.UpdateError, "no password"):
            cm.install_update(cm.check_update())
        self.tag("v99.1.0", 'touch "%s"' % self.marker, version="1.0.0")
        with self.assertRaisesRegex(cm.UpdateError, "nothing was changed"):
            cm.install_update(cm.check_update())
        self.answers[cm.ARCHIVE_URL % "v99.1.0"] = b"junk"
        with self.assertRaisesRegex(cm.UpdateError, "damaged"):
            cm.install_update(cm.check_update())
        with mock.patch.object(cm, "HERE", "/some/checkout"):
            with self.assertRaisesRegex(cm.UpdateError, "git pull"):
                cm.install_update(cm.check_update())
        self.assertFalse(os.path.exists(self.marker))

    def test_archive_cannot_fill_the_disk(self):
        self.tag("v99.1.0", 'touch "%s"' % self.marker, extra=[("big", "0" * 51_000_000)])
        with self.assertRaisesRegex(cm.UpdateError, "unpacks to more"):
            cm.install_update(cm.check_update())
        self.assertFalse(os.path.exists(self.marker))

    def test_redirects_stay_encrypted(self):
        handler, request = cm.HttpsOnly(), cm.urllib.request.Request("https://a.example/")
        self.assertEqual(handler.redirect_request(
            request, None, 302, "", {}, "https://b.example/").full_url, "https://b.example/")
        with self.assertRaises(cm.UpdateError):
            handler.redirect_request(request, None, 302, "", {}, "http://b.example/")

    def test_archive_cannot_write_outside_its_folder(self):
        name = "escaped-%d" % os.getpid()
        self.tag("v99.1.0", "true", extra=[("../../" + name, "x")])
        cm.install_update(cm.check_update())
        self.assertFalse(os.path.exists(os.path.join(tempfile.gettempdir(), name)))


class FakeController:
    """A uinput device shaped like an Xbox controller, with rumble."""

    USB = dict(right=(3, 4), triggers=(2, 5), sticks=(-32768, 32767), top=255)
    BLUETOOTH = dict(right=(2, 5), triggers=(10, 9), sticks=(0, 65535), top=1023)

    def __init__(self, layout, name=b"Fake Xbox Controller"):
        self.layout = layout
        self.fd = os.open("/dev/uinput", os.O_RDWR | os.O_NONBLOCK)
        for kind in (cm.EV_KEY, cm.EV_ABS, cm.EV_FF):
            fcntl.ioctl(self.fd, cm.UI_SET_EVBIT, kind)
        for code in (0x130, 0x131, 0x133, 0x134, 0x136, 0x137, 0x13A, 0x13B, 0x13C, 0x13D, 0x13E):
            fcntl.ioctl(self.fd, cm.UI_SET_KEYBIT, code)
        fcntl.ioctl(self.fd, cm._iow("U", 107, 4), cm.FF_RUMBLE)
        axes = {axis: layout["sticks"] for axis in (0, 1) + layout["right"]}
        axes.update({axis: (0, layout["top"]) for axis in layout["triggers"]})
        axes.update({0x10: (-1, 1), 0x11: (-1, 1)})
        for axis, (low, high) in axes.items():
            fcntl.ioctl(self.fd, cm._iow("U", 103, 4), axis)
            start = (low + high) // 2 if axis not in layout["triggers"] else 0
            fcntl.ioctl(self.fd, cm._iow("U", 4, 28),
                        struct.pack("@H2x6i", axis, start, low, high, 0, 0, 0))
        fcntl.ioctl(self.fd, cm.UI_DEV_SETUP,
                    struct.pack("@4H80sI", 3, 0x045E, 0x028E, 1, name, 16))
        fcntl.ioctl(self.fd, cm.UI_DEV_CREATE)
        self.uploads, self.played, self.open = [], [], True
        self.thread = threading.Thread(target=self._force_feedback)
        self.thread.start()

    def _force_feedback(self):
        """Act as the driver side of rumble, or the kernel waits on us."""
        size = struct.calcsize("P") == 8 and 104 or 96
        while self.open:
            if not select.select([self.fd], [], [], 0.1)[0]:
                continue
            _, _, kind, code, value = cm.EVENT.unpack(os.read(self.fd, cm.EVENT.size))
            if kind == cm.EV_FF:
                self.played.append((code, value))
            elif kind == 0x0101:  # EV_UINPUT; code 1 = upload, 2 = erase
                data = bytearray(size if code == 1 else 12)
                struct.pack_into("@I", data, 0, value)
                begin = 200 if code == 1 else 202
                fcntl.ioctl(self.fd, cm._ioc(3, "U", begin, len(data)), data)
                if code == 1:
                    effect = data[8:]
                    self.uploads.append((struct.unpack_from("@Hh", effect),
                                         struct.unpack_from("@H", effect, 10)[0],
                                         struct.unpack_from("@HH", effect, 16)))
                fcntl.ioctl(self.fd, cm._iow("U", begin + 1, len(data)), data)

    def send(self, kind, code, value):
        os.write(self.fd, cm.EVENT.pack(0, 0, kind, code, value)
                 + cm.EVENT.pack(0, 0, cm.EV_SYN, 0, 0))

    def key(self, *codes, value):
        for code in codes:
            self.send(cm.EV_KEY, code, value)

    def stick(self, axis, position):
        low, high = self.layout["sticks"]
        self.send(cm.EV_ABS, axis, round(low + (position + 1) / 2 * (high - low)))

    def trigger(self, index, amount):
        self.send(cm.EV_ABS, self.layout["triggers"][index], round(amount * self.layout["top"]))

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
                    label = fcntl.ioctl(self.fd, cm._ior("E", 6, 256), bytes(256))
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
            data = os.read(self.fd, cm.EVENT.size * 256)
            assert (cm.EV_SYN, cm.SYN_DROPPED) not in [
                e[2:4] for e in cm.EVENT.iter_unpack(data)], "test listener overflowed"
            found += [e[2:] for e in cm.EVENT.iter_unpack(data)
                      if e[2] not in (cm.EV_SYN, cm.EV_FF)]  # rumble is echoed too


@unittest.skipUnless(os.access("/dev/uinput", os.W_OK) and os.path.isdir("/dev/input"),
                     "needs access to /dev/uinput")
class EndToEndTest(unittest.TestCase):
    layout = FakeController.USB

    program = [PROGRAM]

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.env = dict(os.environ, XDG_RUNTIME_DIR=self.folder.name,
                        XDG_CONFIG_HOME=self.folder.name)
        os.makedirs(self.folder.name + "/couchmouse")
        with open(self.folder.name + "/couchmouse/config.ini", "w") as file:
            file.write("[keyboard]\ncommand = touch %s/osk\n" % self.folder.name)
        self.pad = FakeController(self.layout)
        self.game = Listener(b"Fake Xbox Controller")
        self.daemon = subprocess.Popen([sys.executable] + self.program + ["run"], env=self.env,
                                       stderr=subprocess.PIPE, text=True)
        self.mouse = Listener(b"couchmouse mouse")
        self.keyboard = Listener(b"couchmouse keyboard")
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
        self.assertEqual({(kind, code) for kind, code, _ in moves}, {(cm.EV_REL, cm.REL_X)})
        self.assertAlmostEqual(sum(m[2] for m in moves), 750, delta=150)
        self.mouse.events()

        for index, code in ((1, LEFT), (0, RIGHT)):
            self.pad.trigger(index, 1)
            self.assertEqual(self.mouse.events(), [(cm.EV_KEY, code, 1)])
            self.pad.trigger(index, 0)
            self.assertEqual(self.mouse.events(), [(cm.EV_KEY, code, 0)])

        self.pad.stick(self.layout["right"][1], -1.0)
        scroll = self.mouse.events()
        self.pad.stick(self.layout["right"][1], 0.0)
        self.assertTrue(any(c == cm.REL_WHEEL and v > 0 for _, c, v in scroll))
        self.assertEqual({c for _, c, _ in scroll}, {cm.REL_WHEEL, cm.REL_WHEEL_HI_RES})

        self.pad.key(0x130, value=1)
        self.pad.key(0x130, value=0)
        self.pad.send(cm.EV_ABS, 0x11, -1)
        self.pad.send(cm.EV_ABS, 0x11, 0)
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
                         [(cm.FF_RUMBLE, 450, (0xC000, 0xC000)),
                          (cm.FF_RUMBLE, 150, (0x8000, 0x8000))])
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
        with open(self.folder.name + "/couchmouse/config.ini", "w") as file:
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
        with open(self.folder.name + "/couchmouse/config.ini", "w") as file:
            file.write("broken")
        self.command("reload")
        time.sleep(0.2)
        self.assertEqual(self.command("status"), "active")

    def test_automation_pauses_and_goes_back(self):
        with open(self.folder.name + "/couchmouse/config.ini", "w") as file:
            file.write("[automations]\ncm-test-game = pause\n")
        self.command("reload")
        for before in ("active", "paused"):
            self.command("resume" if before == "active" else "pause")
            game = start_as("cm-test-game")
            time.sleep(2.5)
            self.assertEqual(self.command("status"), "paused")
            self.command("resume")  # taking over by hand still works
            time.sleep(2.5)
            self.assertEqual(self.command("status"), "active")
            game.kill()
            game.wait()
            time.sleep(4.5)
            self.assertEqual(self.command("status"), before)

    def test_opening_the_app_starts_control(self):
        self.command("stop")
        self.daemon.wait(5)
        env = dict(self.env, QT_QPA_PLATFORM="offscreen")
        windows = [subprocess.Popen([sys.executable, PROGRAM], env=env, stderr=subprocess.DEVNULL)]
        time.sleep(2.5)
        self.assertEqual(self.command("status"), "active")
        if cm.find_qt_python():
            self.assertIsNone(windows[0].poll(), "the window should stay open")
            # Opening it again shows the same window instead of a second one.
            self.assertEqual(subprocess.run([sys.executable, PROGRAM], env=env, timeout=10,
                                            stderr=subprocess.DEVNULL).returncode, 0)
            self.assertIsNone(windows[0].poll())
            windows[0].terminate()
        windows[0].wait(5)
        self.assertEqual(self.command("status"), "active", "control outlives the window")
        self.command("stop")
        time.sleep(0.3)

    def test_unplug_releases_click_and_replug_reconnects(self):
        self.pad.trigger(1, 1)
        self.assertEqual(self.mouse.events(), [(1, LEFT, 1)])
        self.pad.close()
        self.assertEqual(self.mouse.events(), [(1, LEFT, 0)])
        self.pad = FakeController(self.layout)
        time.sleep(2.5)
        self.pad.trigger(1, 1)
        self.assertEqual(self.mouse.events(), [(1, LEFT, 1)])


# The real program, with logind's answer read from a file.
SESSION_WRAPPER = """
import importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("cm", %r)
cm = importlib.util.module_from_spec(importlib.util.spec_from_loader("cm", loader))
loader.exec_module(cm)
def state():
    try:
        return open(os.environ["XDG_RUNTIME_DIR"] + "/state").read()
    except OSError:
        return None
cm.session_state = state
cm.Daemon.SCAN = 0.3
sys.exit(cm.main())
""" % PROGRAM


class SessionTest(EndToEndTest):
    """Switching users. Runs only its own tests, not the inherited ones."""

    program = ["-B", "-c", SESSION_WRAPPER]

    def state(self, state):
        with open(self.folder.name + "/state.new", "w") as file:
            file.write(state)
        os.replace(self.folder.name + "/state.new", self.folder.name + "/state")
        time.sleep(1)

    def click(self):
        self.pad.trigger(1, 1)
        self.pad.trigger(1, 0)
        return [e[2] for e in self.mouse.events()]

    def test_control_stops_while_another_user_is_at_the_screen(self):
        self.assertEqual(self.click(), [1, 0], "works where logind isn't in use")
        self.state("active")
        self.pad.trigger(1, 1)
        self.assertEqual(self.mouse.events(), [(1, LEFT, 1)])
        self.state("online")
        self.assertEqual(self.mouse.events(), [(1, LEFT, 0)], "held click is let go")
        self.pad.trigger(1, 0)
        self.assertEqual(self.click(), [])
        self.toggle()
        self.toggle()
        self.assertEqual(self.click(), [], "the pause combo can't bring it back")
        self.state("active")
        self.assertEqual(self.click(), [1, 0])
        self.state("closing")
        self.assertEqual(self.daemon.wait(5), 0, "stops at logout")


for name in dir(EndToEndTest):
    if name.startswith("test_"):
        setattr(SessionTest, name, None)


class BluetoothEndToEndTest(EndToEndTest):
    layout = FakeController.BLUETOOTH


if __name__ == "__main__":
    unittest.main()
