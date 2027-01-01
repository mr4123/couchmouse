"""The couchmouse settings window. Start it with: couchmouse settings"""

import importlib.machinery
import importlib.util
import os
import signal
import sys
import threading

try:
    from PyQt6.QtCore import QEvent, QObject, QPointF, Qt, QTimer, pyqtSignal as Signal
    from PyQt6.QtGui import QIcon, QPainter, QPalette, QPen, QPolygonF
    from PyQt6.QtNetwork import QLocalServer, QLocalSocket
    from PyQt6 import QtWidgets as W
except ImportError:
    from PySide6.QtCore import QEvent, QObject, QPointF, Qt, QTimer, Signal
    from PySide6.QtGui import QIcon, QPainter, QPalette, QPen, QPolygonF
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6 import QtWidgets as W


def load_program():
    """Import the couchmouse script next to this file, which has no .py."""
    sys.dont_write_bytecode = True
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "couchmouse")
    loader = importlib.machinery.SourceFileLoader("couchmouse", path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("couchmouse", loader))
    loader.exec_module(module)
    return module


cm = load_program()

BUTTONS = {
    "rt": "Right trigger", "lt": "Left trigger", "rb": "Right bumper", "lb": "Left bumper",
    "a": "A", "b": "B", "x": "X", "y": "Y",
    "up": "D-pad up", "down": "D-pad down", "left": "D-pad left", "right": "D-pad right",
    "l3": "Left stick press", "r3": "Right stick press",
    "view": "View", "menu": "Menu", "guide": "Xbox button",
}


def percent(value):
    return "%d%%" % round(value * 100)


SLIDERS = (  # setting, title, hint, lowest, highest, step, format
    ("speed", "Pointer speed", "", 200, 5000, 50, "{:.0f} px/s".format),
    ("curve", "Acceleration", "Higher is gentler near the center", 1, 4, 0.1, "{:.1f}".format),
    ("deadzone", "Deadzone", "Raise this if the pointer drifts", 0, 0.5, 0.01, percent),
    ("precision", "Slow pointer speed", "While a \u201cSlow pointer\u201d button is held",
     0.05, 1, 0.05, percent),
    ("scroll_speed", "Scroll speed", "", 1, 60, 1, "{:.0f} /s".format),
    ("trigger_threshold", "Trigger pull", "How far to pull before it clicks", 0.05, 1, 0.05, percent),
)
SWITCHES = (
    ("general", "grab", "Hide the controller from games while control is on"),
    ("general", "rumble", "Rumble on pause and resume"),
    ("general", "notifications", "Show notifications"),
)
ACTIONS = {"none": "Nothing", "mouse_left": "Left click", "mouse_right": "Right click",
           "mouse_middle": "Middle click", "precision": "Slow pointer (hold)"}
MODIFIERS = {"ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "meta": "Super"}
MODIFIER_ALIASES = {"leftctrl": "ctrl", "leftshift": "shift", "leftalt": "alt",
                    "leftmeta": "meta", "super": "meta"}
KEY_LABELS = {
    "esc": "Escape", "up": "Arrow up", "down": "Arrow down", "left": "Arrow left",
    "right": "Arrow right", "pageup": "Page up", "pagedown": "Page down",
    "capslock": "Caps lock", "sysrq": "Print screen", "volumeup": "Volume up",
    "volumedown": "Volume down", "playpause": "Play / pause", "nextsong": "Next track",
    "previoussong": "Previous track", "back": "Browser back", "forward": "Browser forward",
    "minus": "-", "equal": "=", "leftbrace": "[", "rightbrace": "]", "semicolon": ";",
    "apostrophe": "'", "grave": "`", "backslash": "\\", "comma": ",", "dot": ".",
    "slash": "/", "menu": "Menu key", "leftctrl": "Ctrl", "leftshift": "Shift",
    "leftalt": "Alt", "leftmeta": "Super", "rightctrl": "Right Ctrl",
    "rightshift": "Right Shift", "rightalt": "Right Alt", "rightmeta": "Right Super",
}


def key_names():
    """One name per key, in keyboard order."""
    names = {}
    for name, code in cm.KEYS.items():
        names.setdefault(code, name)
    return sorted(names.values(), key=lambda n: KEY_LABELS.get(n, n).lower())


def split_shortcut(action):
    """Return (modifiers, key) for an action the editor can show, or None."""
    *modifiers, key = [part.strip() for part in action.split("+")]
    modifiers = [MODIFIER_ALIASES.get(m, m) for m in modifiers]
    names = {code: name for name, code in cm.KEYS.items()}
    names.update({cm.KEYS[name]: name for name in key_names()})
    if key not in cm.KEYS or not set(modifiers) <= set(MODIFIERS):
        return None
    return modifiers, names[cm.KEYS[key]]


# --- widgets ---------------------------------------------------------------


class WheelGuard(QObject):
    """Lets the wheel scroll the page instead of changing what's under it.

    Without this, scrolling with the controller would alter settings.
    """

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Type.Wheel:
            event.ignore()
            return True
        return False


class Choice(W.QComboBox):
    """A drop-down of (value, label) pairs."""

    guard = None

    def __init__(self, name, options, value, changed=None):
        super().__init__()
        Choice.guard = Choice.guard or WheelGuard()
        self.installEventFilter(Choice.guard)
        self.setAccessibleName(name)
        for option, label in options:
            self.addItem(label, option)
        self.choose(value)
        if changed:
            self.activated.connect(lambda _: changed())

    def choose(self, value):
        if self.findData(value) < 0:
            self.addItem("Custom: %s" % value, value)
        self.setCurrentIndex(self.findData(value))

    def value(self):
        return self.currentData()


class ActionEditor(W.QWidget):
    """Chooses what a button does: nothing, a mouse action, or a shortcut."""

    def __init__(self, name, action, changed):
        super().__init__()
        self.changed = changed
        action = (action or "none").strip().lower()
        shortcut = None if action in ACTIONS else split_shortcut(action)
        modifiers, key = shortcut or ([], "enter")
        self.kind = Choice("Action for " + name, list(ACTIONS.items()) + [("key", "Key or shortcut")],
                           "key" if shortcut else action, self.update_action)
        self.modifiers = {}
        layout = W.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.kind)
        for modifier, label in MODIFIERS.items():
            button = W.QToolButton(text=label, checkable=True, checked=modifier in modifiers)
            button.clicked.connect(self.update_action)
            self.modifiers[modifier] = button
            layout.addWidget(button)
        self.key = Choice("Key for " + name,
                          [(k, KEY_LABELS.get(k, k.capitalize())) for k in key_names()],
                          key, self.update_action)
        layout.addWidget(self.key)
        layout.addStretch()
        self.show_parts()

    def show_parts(self):
        for widget in [self.key] + list(self.modifiers.values()):
            widget.setVisible(self.kind.value() == "key")

    def update_action(self, *_):
        self.show_parts()
        self.changed(self.action())

    def action(self):
        if self.kind.value() != "key":
            return self.kind.value()
        held = [name for name, button in self.modifiers.items() if button.isChecked()]
        return "+".join(held + [self.key.value()])


class ComboPicker(W.QWidget):
    """Chooses the buttons of a combo."""

    def __init__(self, name, buttons, changed):
        super().__init__()
        self.choices = []
        layout = W.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for i in range(max(3, len(buttons))):
            options = [("", "Button\u2026" if i < 2 else "\u2014")] + list(BUTTONS.items())
            choice = Choice("%s, button %d" % (name, i + 1), options,
                            buttons[i] if i < len(buttons) else "",
                            lambda: changed(self.buttons()))
            self.choices.append(choice)
            if i:
                layout.addWidget(W.QLabel("+"))
            layout.addWidget(choice)
        layout.addStretch()

    def buttons(self):
        return [choice.value() for choice in self.choices if choice.value()]


class CurveView(W.QWidget):
    """Draws pointer speed against stick tilt."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(150, 100)
        self.setAccessibleName("Pointer speed against stick tilt")
        self.deadzone, self.curve = 0.0, 1.0

    def show_curve(self, deadzone, curve):
        self.deadzone, self.curve = deadzone, curve
        self.update()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width, height = self.width() - 6, self.height() - 6
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Mid), 1))
        painter.drawPolyline(QPolygonF([QPointF(3, 3), QPointF(3, height + 3),
                                        QPointF(width + 3, height + 3)]))
        points = []
        for i in range(61):
            live = max(0.0, (i / 60 - self.deadzone) / (1 - self.deadzone))
            points.append(QPointF(3 + width * i / 60, 3 + height * (1 - live ** self.curve)))
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Highlight), 2.5))
        painter.drawPolyline(QPolygonF(points))


def hint(text):
    label = W.QLabel(text)
    label.setWordWrap(True)
    label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
    return label


def remove_button(name, clicked):
    button = W.QPushButton("Remove")
    button.setAccessibleName("Remove " + name)
    button.clicked.connect(lambda: clicked())
    return button


def page(*items):
    """A scrolling tab page with widgets and layouts stacked from the top."""
    content = W.QWidget()
    layout = W.QVBoxLayout(content)
    layout.setSpacing(12)
    for item in items:
        layout.addLayout(item) if isinstance(item, W.QLayout) else layout.addWidget(item)
    layout.addStretch()
    area = W.QScrollArea(widgetResizable=True)
    area.setFrameShape(W.QFrame.Shape.NoFrame)
    area.setWidget(content)
    return area


def empty(layout):
    """Delete everything in a layout."""
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            empty(item.layout())


# --- the window ------------------------------------------------------------


class Window(W.QMainWindow):
    finished = Signal(object, object)  # callback and result of a background task

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.update_found = None
        self.setWindowTitle("couchmouse")
        self.setWindowIcon(QIcon.fromTheme("input-gaming"))
        self.finished.connect(lambda callback, result: callback(result))

        self.state = W.QLabel()
        self.power = W.QPushButton(clicked=self.toggle_power)
        header = W.QHBoxLayout()
        header.addWidget(self.state)
        header.addStretch()
        header.addWidget(self.power)
        self.problem = W.QLabel(wordWrap=True, visible=False)
        self.problem.setTextFormat(Qt.TextFormat.PlainText)  # may quote the config file
        self.tabs = W.QTabWidget()
        body = W.QWidget()
        layout = W.QVBoxLayout(body)
        layout.addLayout(header)
        layout.addWidget(self.problem)
        layout.addWidget(self.tabs)
        self.setCentralWidget(body)

        self.save_timer = QTimer(self, singleShot=True, interval=150)
        self.save_timer.timeout.connect(self.save)
        self.status_timer = QTimer(self, interval=1500)
        self.status_timer.timeout.connect(self.show_status)
        self.status_timer.start()

        self.load()
        self.show_status()
        self.resize(860, 660)

    def in_background(self, work, callback):
        """Run work() in a thread, then callback(result or the UpdateError)."""
        def target():
            try:
                result = work()
            except cm.UpdateError as error:
                result = error
            except Exception as error:  # a stuck "Checking..." would be worse
                result = cm.UpdateError(str(error))
            self.finished.emit(callback, result)
        threading.Thread(target=target, daemon=True).start()

    # --- loading and saving

    def load(self):
        problem = ""
        try:
            self.config = cm.load_config(self.path).raw
        except (cm.ConfigError, OSError, UnicodeDecodeError) as error:
            self.config = cm.Config().raw
            problem = ("Your config file has a mistake, so defaults are shown: %s. Saving a change "
                       "starts a fresh file and keeps the old one as config.ini.bak." % error)
        self.show_problem(problem)
        buttons = self.config["buttons"]
        self.combos = [{"buttons": [b.strip() for b in name.split("+")], "action": buttons.pop(name)}
                       for name in list(buttons) if "+" in name]
        self.automations = [{"name": name, "action": action.strip().lower()}
                            for name, action in self.config["automations"].items()]
        current = max(0, self.tabs.currentIndex())
        while self.tabs.count():
            old = self.tabs.widget(0)
            self.tabs.removeTab(0)
            old.deleteLater()
        for title, build in (("Pointer", self.pointer_page), ("Buttons", self.buttons_page),
                             ("Combos", self.combos_page), ("Automations", self.automations_page),
                             ("General", self.general_page)):
            self.tabs.addTab(build(), title)
        self.tabs.setCurrentIndex(current)

    def show_problem(self, text):
        self.problem.setText(text)
        self.problem.setVisible(bool(text))

    def changed(self, *_):
        self.save_timer.start()

    def collect(self):
        """Return (settings to save, whether an unfinished entry was left out)."""
        buttons, rules, unfinished = dict(self.config["buttons"]), {}, False
        for combo in self.combos:
            if len(set(combo["buttons"])) < 2:
                unfinished = True
                continue
            name = "+".join(combo["buttons"])
            if name in buttons:
                raise cm.ConfigError("the combo '%s' is there twice" % name)
            buttons[name] = combo["action"]
        for rule in self.automations:
            name = rule["name"].strip().lower()
            if not name:
                unfinished = True
                continue
            if name in rules:
                raise cm.ConfigError("there are two automations for '%s'" % name)
            rules[name] = rule["action"]
        return dict(self.config, buttons=buttons, automations=rules), unfinished

    def save(self):
        self.save_timer.stop()
        try:
            wanted, unfinished = self.collect()
            cm.save_config(self.path, wanted)
        except (cm.ConfigError, OSError) as error:
            self.show_problem("Not saved: %s." % error)
            self.statusBar().clearMessage()
            return
        cm.send("reload")
        self.show_problem("")
        self.statusBar().showMessage(
            "Saved, except an unfinished entry" if unfinished else "Saved", 4000)

    def closeEvent(self, event):
        if self.save_timer.isActive():
            self.save()
        super().closeEvent(event)

    def reset(self):
        answer = W.QMessageBox.question(
            self, "Reset all settings?", "Reset all settings to their defaults?\n\n"
            "Your current file is kept as config.ini.bak.")
        if answer == W.QMessageBox.StandardButton.Yes:
            self.save_timer.stop()
            try:
                cm.reset_config(self.path)
            except OSError as error:
                self.show_problem("Not reset: %s." % error)
                return
            cm.send("reload")
            self.load()

    # --- pages

    def set_value(self, section, name, value):
        self.config[section][name] = value
        self.changed()

    def pointer_page(self):
        pointer = self.config["pointer"]
        curve = CurveView()

        def draw():
            curve.show_curve(float(pointer["deadzone"]), float(pointer["curve"]))
        draw()
        top = W.QHBoxLayout()
        top.addWidget(curve)
        top.addWidget(hint("Pointer speed (up) against stick tilt (across). The flat part is the "
                           "deadzone. A deeper bend gives finer control over small movements."), 1)

        grid = W.QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setColumnMinimumWidth(
            0, self.fontMetrics().horizontalAdvance("While a \u201cSlow pointer\u201d button is held") + 8)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(10)
        for row, (name, title, note, low, high, step, show) in enumerate(SLIDERS):
            self.add_slider(grid, row, name, title, note, low, high, step, show, draw)
        natural = self.switch("pointer", "natural_scroll", "Natural scrolling (content follows the stick)")
        return page(top, grid, natural)

    def add_slider(self, grid, row, name, title, note, low, high, step, show, draw):
        pointer = self.config["pointer"]
        slider = W.QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, round((high - low) / step))
        slider.setPageStep(max(1, slider.maximum() // 10))
        slider.setValue(round((float(pointer[name]) - low) / step))
        slider.setAccessibleName(title)
        Choice.guard = Choice.guard or WheelGuard()
        slider.installEventFilter(Choice.guard)
        value = W.QLabel(show(float(pointer[name])))
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        value.setMinimumWidth(self.fontMetrics().horizontalAdvance("5000 px/s "))

        def moved(position):
            number = round(low + position * step, 2)
            pointer[name] = "%g" % number
            value.setText(show(number))
            draw()
            if not slider.isSliderDown():
                self.changed()
        slider.valueChanged.connect(moved)
        slider.sliderReleased.connect(self.changed)
        label = W.QVBoxLayout()
        label.setSpacing(0)
        label.addWidget(W.QLabel(title))
        if note:
            label.addWidget(hint(note))
        grid.addLayout(label, row, 0)
        grid.addWidget(slider, row, 1)
        grid.addWidget(value, row, 2)

    def switch(self, section, name, title):
        box = W.QCheckBox(title)
        box.setChecked(self.config[section][name].lower() in ("yes", "true", "on", "1"))
        box.toggled.connect(lambda on: self.set_value(section, name, "yes" if on else "no"))
        return box

    def buttons_page(self):
        grid = W.QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setHorizontalSpacing(18)
        for row, (name, title) in enumerate(BUTTONS.items()):
            grid.addWidget(W.QLabel(title), row, 0)
            grid.addWidget(ActionEditor(
                title, self.config["buttons"].get(name),
                lambda action, name=name: self.set_value("buttons", name, action)), row, 1)
        return page(hint("What each button does on its own."), grid)

    def combos_page(self):
        fixed = W.QGridLayout()
        fixed.setColumnStretch(1, 1)
        fixed.setHorizontalSpacing(18)
        for row, (name, title) in enumerate((("toggle", "Pause / resume"),
                                             ("keyboard", "On-screen keyboard"))):
            value = self.config["combos"][name].strip().lower()
            chosen = [] if value in ("", "none") else [b.strip() for b in value.split("+")]
            fixed.addWidget(W.QLabel(title), row, 0)
            fixed.addWidget(ComboPicker(title, chosen, lambda buttons, name=name: self.set_value(
                "combos", name, "+".join(buttons) or "none")), row, 1)
        self.combo_rows = W.QVBoxLayout()
        self.combo_rows.setSpacing(12)
        self.show_combos()
        add = W.QPushButton("Add a combo", clicked=self.add_combo)
        return page(hint("Buttons pressed together. The pause combo is the only thing couchmouse "
                         "reacts to while paused."),
                    fixed, self.combo_rows, self.left(add))

    @staticmethod
    def left(widget):
        row = W.QHBoxLayout()
        row.addWidget(widget)
        row.addStretch()
        return row

    def add_combo(self):
        self.combos.append({"buttons": ["view"], "action": "enter"})
        self.show_combos()

    def show_combos(self):
        empty(self.combo_rows)
        for number, combo in enumerate(self.combos, 1):
            name = "combo %d" % number

            def set_part(part, value, combo=combo):
                combo[part] = value
                self.changed()

            def remove(combo=combo):
                self.combos.remove(combo)
                self.show_combos()
                self.changed()
            box = W.QGroupBox()
            layout = W.QGridLayout(box)
            layout.setColumnStretch(1, 1)
            layout.addWidget(W.QLabel("Press"), 0, 0)
            layout.addWidget(ComboPicker(name, combo["buttons"],
                                         lambda value, f=set_part: f("buttons", value)), 0, 1)
            layout.addWidget(W.QLabel("to do"), 1, 0)
            layout.addWidget(ActionEditor(name, combo["action"],
                                          lambda value, f=set_part: f("action", value)), 1, 1)
            layout.addWidget(remove_button(name, remove), 0, 2)
            self.combo_rows.addWidget(box)

    def automations_page(self):
        self.automation_rows = W.QVBoxLayout()
        self.show_automations()
        add = W.QPushButton("Add an automation", clicked=self.add_automation)
        return page(hint("Pause control, or turn it on, while a program is running. When it closes, "
                         "control goes back to how it was. If several apply, pausing wins. Your pause "
                         "combo still works at any time."),
                    self.automation_rows, self.left(add))

    def add_automation(self):
        self.automations.append({"name": "", "action": "pause"})
        self.show_automations()

    def show_automations(self):
        empty(self.automation_rows)
        running = cm.running_programs() if self.automations else []
        for number, rule in enumerate(self.automations, 1):
            self.automation_rows.addWidget(self.automation_row(number, rule, running))

    def automation_row(self, number, rule, running):
        name = "automation %d" % number
        program = W.QComboBox(editable=True)
        program.installEventFilter(Choice.guard)
        program.setAccessibleName("Program for " + name)
        program.setMinimumContentsLength(22)
        program.lineEdit().setPlaceholderText("Choose or type a program")
        steam = "Any Steam game"
        program.setInsertPolicy(W.QComboBox.InsertPolicy.NoInsert)
        program.completer().setCompletionMode(W.QCompleter.CompletionMode.PopupCompletion)
        program.addItems([steam] + running)
        labels = {label.lower(): label for label in running}
        labels[cm.STEAM_GAME] = steam
        program.setCurrentIndex(-1)
        program.setEditText(labels.get(rule["name"], rule["name"]))

        def set_program(text):
            name = cm.STEAM_GAME if text == steam else text
            if name.strip().lower() != rule["name"]:
                rule["name"] = name.strip().lower()
                self.changed()
        program.activated.connect(lambda _: set_program(program.currentText()))
        program.lineEdit().editingFinished.connect(lambda: set_program(program.currentText()))

        def set_action():
            rule["action"] = action.value()
            self.changed()
        action = Choice("Action for " + name, [("pause", "pause control"), ("resume", "turn control on")],
                        rule["action"], set_action)

        def remove():
            self.automations.remove(rule)
            self.show_automations()
            self.changed()
        row = W.QWidget()
        layout = W.QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (W.QLabel("While"), program, W.QLabel("is running,"), action):
            layout.addWidget(widget)
        layout.addStretch()
        layout.addWidget(remove_button(name, remove))
        return row

    def general_page(self):
        command = W.QLineEdit(self.config["keyboard"]["command"])
        command.setPlaceholderText("Detect automatically")
        command.editingFinished.connect(
            lambda: command.text() != self.config["keyboard"]["command"]
            and self.set_value("keyboard", "command", command.text()))
        form = W.QFormLayout()
        form.addRow("On-screen keyboard command:", command)

        updates = W.QGroupBox("Updates")
        self.update_text = W.QLabel("Version %s" % cm.__version__, wordWrap=True)
        self.update_text.setTextFormat(Qt.TextFormat.PlainText)
        self.check_button = W.QPushButton("Check for updates", clicked=self.check_updates)
        self.install_button = W.QPushButton("Install update", clicked=self.install_update, visible=False)
        layout = W.QHBoxLayout(updates)
        layout.addWidget(self.update_text, 1)
        layout.addWidget(self.install_button)
        layout.addWidget(self.check_button)

        reset = W.QPushButton("Reset all settings\u2026", clicked=self.reset)
        place = hint("Settings are saved in " + self.path)
        place.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return page(*[self.switch(*switch) for switch in SWITCHES], form, updates,
                    self.left(reset), place)

    # --- status and updates

    def show_status(self):
        running = cm.find_running()
        self.running = running[1] if running else "stopped"
        text, color, button = {
            "active": ("Control is on", "#2e9e3f", "Pause"),
            "paused": ("Control is paused", "#d08000", "Resume"),
            "stopped": ("Not running", "#888888", "Start")}[self.running]
        self.state.setText('<span style="color:%s">\u25cf</span>&nbsp; <b>%s</b>' % (color, text))
        self.power.setText(button)

    def toggle_power(self):
        if self.running == "stopped":
            self.start_control()
        else:
            cm.send("pause" if self.running == "active" else "resume")
            QTimer.singleShot(150, self.show_status)

    def start_control(self):
        if cm.find_running():
            return
        cm.spawn(cm.own_command(self.path, "run"))

        def check():
            self.show_status()
            if self.running == "stopped":
                self.show_problem("couchmouse couldn't start. To see why, run "
                                  "\u201ccouchmouse run\u201d in a terminal.")
        QTimer.singleShot(1000, check)

    def set_update_text(self, text):
        self.update_text.setText("Version %s\n%s" % (cm.__version__, text))

    def check_updates(self):
        self.check_button.setEnabled(False)
        self.set_update_text("Checking GitHub\u2026")
        self.in_background(cm.check_update, self.show_update)

    def show_update(self, update):
        self.check_button.setEnabled(True)
        self.update_found = None
        if isinstance(update, cm.UpdateError):
            self.set_update_text(str(update))
        elif update:
            self.update_found = update
            self.set_update_text("Version %s is available.\n\n%s" % (update["version"], update["notes"]))
            self.tabs.setTabText(self.tabs.count() - 1, "General (update available)")
        else:
            self.set_update_text("You have the latest version.")
        self.install_button.setVisible(bool(self.update_found))

    def install_update(self):
        update = self.update_found
        self.save()
        self.check_button.setEnabled(False)
        self.install_button.setEnabled(False)
        self.set_update_text("Installing version %s\u2026" % update["version"])
        self.in_background(lambda: cm.install_update(update), self.update_installed)

    def update_installed(self, error):
        self.install_button.setEnabled(True)
        if error:
            self.show_update(error)
            return
        # This process still runs the old code, so replace it with the new one.
        server.close()
        os.execv(sys.executable, [sys.executable, os.path.realpath(__file__), self.path])


# --- startup ---------------------------------------------------------------

server = QLocalServer()


def show_existing(name):
    """Bring an open settings window forward. Two would overwrite each other."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(500):
        return False
    # Wayland only lets a window take focus with the launcher's token.
    socket.write(os.environ.get("XDG_ACTIVATION_TOKEN", "-").encode())
    socket.waitForBytesWritten(500)
    socket.disconnectFromServer()
    return True


def listen(name, window):
    def connected():
        socket = server.nextPendingConnection()
        socket.waitForReadyRead(500)
        token = bytes(socket.readAll()).decode(errors="replace")
        if token not in ("", "-"):
            os.environ["XDG_ACTIVATION_TOKEN"] = token
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.show()
        window.raise_()
        window.activateWindow()
        socket.deleteLater()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    server.newConnection.connect(connected)
    QLocalServer.removeServer(name)  # left behind by a crash
    server.listen(name)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else cm.config_path()
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = W.QApplication(sys.argv[:1])
    app.setApplicationName("couchmouse")
    app.setDesktopFileName("couchmouse")
    name = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~/.cache"),
                        "couchmouse-settings")
    start = "--start" in sys.argv
    if show_existing(name):
        if start and not cm.find_running():
            cm.spawn(cm.own_command(path, "run"))
        return 0
    window = Window(path)
    listen(name, window)
    window.show()
    if start:
        window.start_control()
    window.check_updates()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
