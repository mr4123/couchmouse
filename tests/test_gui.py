"""Drives the settings window without a display. Needs PyQt6 or PySide6."""

import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

try:
    sys.path.insert(0, HERE)
    import couchmouse_gui as gui
except ImportError:
    gui = None


@unittest.skipUnless(gui, "needs PyQt6 or PySide6")
class WindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = gui.W.QApplication.instance() or gui.W.QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = self.folder.name + "/config.ini"
        self.sent = []
        for name, value in (("find_running", lambda: (1, "active")), ("send", self.sent.append),
                            ("running_programs", lambda: ["firefox", "My Game.exe"])):
            patch = mock.patch.object(gui.cm, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def open(self, text=None):
        if text is not None:
            with open(self.path, "w") as file:
                file.write(text)
        self.window = gui.Window(self.path)
        self.addCleanup(self.window.deleteLater)
        self.window.show()

    def named(self, name):
        found = [w for w in self.window.findChildren(gui.W.QWidget)
                 if w.accessibleName() == name and not w.isHidden()]
        self.assertTrue(found, name)
        return found[-1]

    def pick(self, name, value):
        box = self.named(name)
        box.choose(value)
        box.activated.emit(box.currentIndex())

    def saved(self):
        self.assertTrue(self.window.save_timer.isActive(), "nothing was changed")
        self.window.save()
        self.assertEqual(self.window.problem.text(), "")
        self.assertEqual(self.sent.pop(), "reload")
        return gui.cm.load_config(self.path)

    def test_opening_changes_nothing(self):
        text = ("[pointer]\nspeed = 1234\n[buttons]\na = leftctrl+c\nb = a+b\nview+a = alt+tab\n"
                "[automations]\nkodi = resume\n")
        self.open(text)
        self.assertFalse(self.window.save_timer.isActive())
        self.window.save()
        with open(self.path) as file:
            self.assertEqual(file.read(), text)

    def test_slider_and_buttons(self):
        self.open()
        self.named("Pointer speed").setValue(36)
        self.assertEqual(self.saved().speed, 2000)
        self.pick("Action for A", "mouse_middle")
        self.assertEqual(self.saved().buttons["a"], (0x112,))
        self.pick("Action for B", "key")
        self.pick("Key for B", "c")
        ctrl = [w for w in self.named("Key for B").parent().findChildren(gui.W.QToolButton)
                if w.text() == "Ctrl"][0]
        ctrl.click()
        self.assertEqual(self.saved().buttons["b"], (29, 46))

    def test_combos(self):
        self.open()
        self.window.add_combo()
        self.window.changed()
        self.window.save()  # unfinished: left out, but not an error
        self.assertEqual(gui.cm.load_config(self.path).mappings, {})
        self.pick("combo 1, button 2", "a")
        self.pick("Key for combo 1", "f5")
        self.assertEqual(self.saved().mappings, {frozenset(("view", "a")): (63,)})
        self.pick("combo 1, button 2", "menu")  # that's the pause combo
        self.window.save()
        self.assertIn("used twice", self.window.problem.text())
        self.assertEqual(len(gui.cm.load_config(self.path).mappings), 1)
        self.named("Remove combo 1").click()
        self.assertEqual(self.saved().mappings, {})
        self.pick("Pause / resume, button 2", "guide")
        self.assertEqual(self.saved().combos["toggle"], {"view", "guide"})

    def test_automations(self):
        self.open()
        self.window.add_automation()
        program = self.named("Program for automation 1")
        program.setCurrentIndex(0)
        program.activated.emit(0)
        self.assertEqual(self.saved().automations, {"steam-game": "pause"})
        self.window.add_automation()
        program = self.named("Program for automation 2")
        program.setEditText("Kodi*")
        program.lineEdit().editingFinished.emit()
        self.pick("Action for automation 2", "resume")
        self.assertEqual(self.saved().automations, {"steam-game": "pause", "kodi*": "resume"})
        self.window.load()
        self.assertEqual(self.named("Program for automation 1").currentText(), "Any Steam game")
        self.named("Remove automation 1").click()
        self.assertEqual(self.saved().automations, {"kodi*": "resume"})

    def test_broken_config_is_explained(self):
        self.open("[pointer]\nspeed = fast\n")
        self.assertIn("fast", self.window.problem.text())

    def test_scrolling_does_not_change_settings(self):
        self.open()
        core = sys.modules[type(self.window).__mro__[1].__module__.split(".")[0] + ".QtCore"]
        qtgui = sys.modules[type(self.window).__mro__[1].__module__.split(".")[0] + ".QtGui"]
        for name in ("Pointer speed", "Action for A"):
            widget = self.named(name)
            event = qtgui.QWheelEvent(
                core.QPointF(5, 5), core.QPointF(5, 5), core.QPoint(0, 0), core.QPoint(0, -120),
                gui.Qt.MouseButton.NoButton, gui.Qt.KeyboardModifier.NoModifier,
                gui.Qt.ScrollPhase.NoScrollPhase, False)
            self.app.sendEvent(widget, event)
        self.assertFalse(self.window.save_timer.isActive())

    def test_update_is_offered(self):
        self.open()
        self.window.show_update({"version": "9.9", "tag": "v9.9", "notes": "News"})
        self.assertIn("9.9 is available", self.window.update_text.text())
        self.assertFalse(self.window.install_button.isHidden())
        self.window.show_update(gui.cm.UpdateError("No network"))
        self.assertIn("No network", self.window.update_text.text())
        self.assertTrue(self.window.install_button.isHidden())


if __name__ == "__main__":
    unittest.main()
