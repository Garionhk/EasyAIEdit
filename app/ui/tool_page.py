"""One page per tool, built from its description in app/tools.py.

Left: the engine, the pictures, the tool's own questions, the mask controls,
the seed and the Run button. Right: the mask canvas (for tools that take one)
and the result with its before/after divider, over a strip of everything made
on this page.
"""
from __future__ import annotations

import random
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QMenu, QPlainTextEdit, QProgressBar, QPushButton,
    QRadioButton, QScrollArea, QSlider, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from app import edit, preflight
from app.i18n import t
from app.tools import ENGINE_LABELS, NO_MASK, TOOLS, Field, Tool, defaults
from app.ui.compare import CompareView, ResultStrip
from app.ui.mask_canvas import MaskCanvas
from app.ui.widgets import DropZone, Switch, open_folder

IMAGE_KINDS = {".png", ".jpg", ".jpeg", ".jfif", ".jpe", ".webp", ".bmp", ".tif", ".tiff"}


class _Slider(QWidget):
    """A slider with its number beside it, for float values."""

    def __init__(self, low: float, high: float, step: float, value: float, parent=None):
        super().__init__(parent)
        self.step = step
        self.low = low
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, int(round((high - low) / step)))
        self.number = QDoubleSpinBox()
        self.number.setRange(low, high)
        self.number.setSingleStep(step)
        self.number.setDecimals(2 if step < 0.1 else 1)
        self.number.setFixedWidth(72)
        row.addWidget(self.slider, 1)
        row.addWidget(self.number)
        self.slider.valueChanged.connect(
            lambda i: self.number.setValue(self.low + i * self.step))
        self.number.valueChanged.connect(
            lambda v: self.slider.setValue(int(round((v - self.low) / self.step))))
        self.set_value(value)

    def value(self) -> float:
        return round(self.number.value(), 3)

    def set_value(self, value: float) -> None:
        self.number.setValue(float(value))


class ToolPage(QWidget):
    #: The main window owns the engine; a page only asks.
    run_requested = Signal(object)          # edit.Request
    stop_requested = Signal()
    #: Send a result to another tool: (tool key, picture path).
    send_to = Signal(str, str)

    def __init__(self, tool: Tool, cfg, parent=None):
        super().__init__(parent)
        self.tool = tool
        self.cfg = cfg
        self.status: preflight.Status | None = None
        self.engine = cfg.get("engine") if cfg.get("engine") in tool.engines else tool.engines[0]
        self._inputs: dict[str, QWidget] = {}
        self._zones: dict[str, DropZone] = {}
        self._last_request: edit.Request | None = None
        self._busy = False
        #: Runs a small job on the engine: helper(work, done, failed), where
        #: work(client, workflow_dir) runs off the interface thread. Set by
        #: the main window, which owns the engine.
        self.helper = None
        self._build()
        # Labels and button rows sit on a panel's colour, not on their own.
        self.setStyleSheet("QFrame#Panel QLabel, QFrame#Panel QRadioButton, QFrame#Panel QCheckBox, "
                           "QWidget#Row {background: transparent;}")

    # ----------------------------------------------------------------- build
    def _build(self) -> None:
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        # The questions scroll; the Run button underneath them never does.
        side = QWidget()
        side.setFixedWidth(380)
        side_col = QVBoxLayout(side)
        side_col.setContentsMargins(0, 0, 0, 0)
        side_col.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        panel = QWidget()
        col = QVBoxLayout(panel)
        col.setContentsMargins(20, 18, 16, 12)
        col.setSpacing(10)
        scroll.setWidget(panel)
        side_col.addWidget(scroll, 1)
        footer = QWidget()
        foot = QVBoxLayout(footer)
        foot.setContentsMargins(20, 6, 16, 14)
        foot.setSpacing(8)
        side_col.addWidget(footer)
        row.addWidget(side)

        heading = QLabel(f"{self.tool.icon}  {t(self.tool.title)}")
        heading.setObjectName("Big")
        col.addWidget(heading)
        blurb = QLabel(t(self.tool.blurb))
        blurb.setObjectName("Hint")
        blurb.setWordWrap(True)
        col.addWidget(blurb)

        # Engine
        if len(self.tool.engines) > 1:
            col.addWidget(self._heading(t("Engine")))
            engines = QHBoxLayout()
            self._engine_group = QButtonGroup(self)
            for engine in self.tool.engines:
                button = QRadioButton(ENGINE_LABELS[engine])
                button.setChecked(engine == self.engine)
                button.toggled.connect(
                    lambda on, e=engine: on and self._set_engine(e))
                self._engine_group.addButton(button)
                engines.addWidget(button)
            engines.addStretch(1)
            col.addLayout(engines)

        # Pictures
        for index, (key, label) in enumerate(self.tool.images, start=1):
            zone = DropZone(t(label, n=index), IMAGE_KINDS,
                            compact=len(self.tool.images) > 1)
            zone.changed.connect(lambda path, k=key: self._on_image(k, path))
            self._zones[key] = zone
            col.addWidget(zone)

        self._update_slots()

        # The tool's own questions
        self._dependent: list = []
        for f in self.tool.fields:
            widget = self._field(f)
            self._inputs[f.key] = widget
            if f.kind != "switch":
                heading = self._heading(t(f.label))
                widget.setProperty("heading", heading)
                col.addWidget(heading)
            col.addWidget(widget)
            if f.hint:
                hint = QLabel(t(f.hint))
                hint.setObjectName("Hint")
                hint.setWordWrap(True)
                col.addWidget(hint)
            widget.setProperty("engines", f.engines)
            if f.engines:
                widget.setVisible(self.engine in f.engines)
            if f.show_when:
                self._dependent.append((f, widget, hint if f.hint else None))
        for f, widget, hint in self._dependent:
            source = self._inputs[f.show_when[0]]
            source.currentIndexChanged.connect(self._update_dependent)
        self._update_dependent()

        if self.tool.mask != NO_MASK:
            col.addWidget(self._mask_controls())

        # Seed
        seed_row = QHBoxLayout()
        self.lock_seed = Switch(t("Same seed every time"))
        self.seed = QSpinBox()
        self.seed.setRange(1, 2 ** 31 - 1)
        self.seed.setValue(random.randint(1, 2 ** 31 - 1))
        self.seed.setEnabled(False)
        self.lock_seed.toggled.connect(self.seed.setEnabled)
        seed_row.addWidget(self.lock_seed, 1)
        seed_row.addWidget(self.seed)
        col.addLayout(seed_row)

        col.addStretch(1)

        self.notice = QLabel("")
        self.notice.setObjectName("Hint")
        self.notice.setWordWrap(True)
        foot.addWidget(self.notice)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        foot.addWidget(self.progress)
        self.state = QLabel("")
        self.state.setObjectName("Hint")
        self.state.setWordWrap(True)
        foot.addWidget(self.state)

        buttons = QHBoxLayout()
        self.run_button = QPushButton(t("Run"))
        self.run_button.setObjectName("Primary")
        self.run_button.setMinimumHeight(40)
        self.run_button.clicked.connect(self._run)
        self.stop_button = QPushButton(t("Stop"))
        self.stop_button.setMinimumHeight(40)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_requested.emit)
        buttons.addWidget(self.run_button, 1)
        buttons.addWidget(self.stop_button)
        foot.addLayout(buttons)

        # Right side: mask and result
        right = QWidget()
        right_col = QVBoxLayout(right)
        right_col.setContentsMargins(8, 12, 16, 12)
        right_col.setSpacing(8)
        self.tabs = QTabWidget()
        self.canvas: MaskCanvas | None = None
        if self.tool.mask != NO_MASK:
            self.canvas = MaskCanvas()
            self.canvas.painted.connect(self._on_painted)
            self.tabs.addTab(self.canvas, t("Mask"))
        self.compare = CompareView()
        self.tabs.addTab(self.compare, t("Result"))
        right_col.addWidget(self.tabs, 1)

        strip_row = QHBoxLayout()
        self.results = ResultStrip()
        self.results.chosen.connect(self._show_result)
        strip_row.addWidget(self.results, 1)
        actions = QVBoxLayout()
        self.use_button = QPushButton(t("Use as input…"))
        self.use_button.setEnabled(False)
        self.use_button.clicked.connect(self._send_menu)
        folder = QPushButton(t("Open folder"))
        folder.clicked.connect(lambda: open_folder(self.cfg.output_dir()))
        actions.addWidget(self.use_button)
        actions.addWidget(folder)
        actions.addStretch(1)
        strip_row.addLayout(actions)
        right_col.addLayout(strip_row)
        row.addWidget(right, 1)

    def _heading(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("Heading")
        return label

    def _field(self, f: Field) -> QWidget:
        if f.kind == "text":
            box = QPlainTextEdit()
            box.setPlainText(str(f.default))
            # A free prompt gets room to be written in.
            box.setFixedHeight(150 if f.key == "prompt" else 84)
            return box
        if f.kind == "line":
            box = QLineEdit(str(f.default))
            return box
        if f.kind == "choice":
            box = QComboBox()
            for value, label in f.options:
                box.addItem(t(label), value)
            box.setCurrentIndex(max(0, box.findData(f.default)))
            return box
        if f.kind == "multi":
            holder = QWidget()
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 0, 0, 0)
            for value, label in f.options:
                tick = QCheckBox(t(label))
                tick.setProperty("value", value)
                tick.setChecked(value in (f.default or []))
                line.addWidget(tick)
            line.addStretch(1)
            return holder
        if f.kind == "slider":
            low, high, step = f.limits
            return _Slider(low, high, step, float(f.default))
        if f.kind == "switch":
            switch = Switch(t(f.label))
            switch.setChecked(bool(f.default))
            return switch
        raise ValueError(f"unknown field kind {f.kind}")

    def _mask_controls(self) -> QWidget:
        box = QFrame()
        box.setObjectName("Panel")
        col = QVBoxLayout(box)
        col.setContentsMargins(12, 10, 12, 10)
        col.setSpacing(8)
        col.addWidget(self._heading(t("Where to change")))

        modes = QHBoxLayout()
        self.paint_mode = QRadioButton(t("Paint it"))
        self.name_mode = QRadioButton(t("Name it"))
        self.paint_mode.setChecked(True)
        modes.addWidget(self.paint_mode)
        modes.addWidget(self.name_mode)
        if not self.tool.allow_name:
            self.name_mode.setVisible(False)
        modes.addStretch(1)
        col.addLayout(modes)

        self.mask_name = QLineEdit(self.tool.mask_name)
        self.mask_name.setPlaceholderText(t("for example: the red jacket"))
        self.mask_name.setVisible(False)
        col.addWidget(self.mask_name)

        # Find objects: the vision model lists what it sees, you pick one (or
        # type your own), and SAM 3.1 masks it.
        self.name_tools = QWidget()
        self.name_tools.setObjectName("Row")
        names_col = QVBoxLayout(self.name_tools)
        names_col.setContentsMargins(0, 0, 0, 0)
        names_col.setSpacing(6)
        name_buttons = QHBoxLayout()
        self.find_button = QPushButton(t("Find objects"))
        self.find_button.setToolTip(t("Let the AI list what is in the picture, then pick one."))
        self.find_button.clicked.connect(self._find_objects)
        self.show_mask_button = QPushButton(t("Show mask"))
        self.show_mask_button.setToolTip(t("Let SAM 3.1 mark it on the picture, so you "
                                           "can check it and touch it up with the brush."))
        self.show_mask_button.clicked.connect(self._show_mask)
        name_buttons.addWidget(self.find_button)
        name_buttons.addWidget(self.show_mask_button)
        name_buttons.addStretch(1)
        names_col.addLayout(name_buttons)
        self.found = QListWidget()
        self.found.setVisible(False)
        self.found.setMaximumHeight(150)
        self.found.itemClicked.connect(lambda item: self._pick_name(item.text()))
        self.found.itemDoubleClicked.connect(
            lambda item: (self._pick_name(item.text()), self._show_mask()))
        names_col.addWidget(self.found)
        self.name_tools.setVisible(False)
        col.addWidget(self.name_tools)

        self.brush_row = QWidget()
        self.brush_row.setObjectName("Row")
        brush = QHBoxLayout(self.brush_row)
        brush.setContentsMargins(0, 0, 0, 0)
        brush.addWidget(QLabel(t("Brush")))
        self.brush_size = QSlider(Qt.Horizontal)
        self.brush_size.setRange(4, 400)
        self.brush_size.setValue(60)
        self.brush_size.valueChanged.connect(
            lambda v: self.canvas and self.canvas.set_brush_size(v))
        brush.addWidget(self.brush_size, 1)
        self.eraser = QCheckBox(t("Eraser"))
        self.eraser.toggled.connect(lambda on: self.canvas and self.canvas.set_erasing(on))
        brush.addWidget(self.eraser)
        col.addWidget(self.brush_row)

        self.mask_buttons = QWidget()
        self.mask_buttons.setObjectName("Row")
        line = QHBoxLayout(self.mask_buttons)
        line.setContentsMargins(0, 0, 0, 0)
        invert = QPushButton(t("Invert"))
        invert.clicked.connect(lambda: self.canvas and self.canvas.invert())
        clear = QPushButton(t("Clear"))
        clear.clicked.connect(lambda: self.canvas and self.canvas.clear())
        line.addWidget(invert)
        line.addWidget(clear)
        line.addStretch(1)
        col.addWidget(self.mask_buttons)

        self.mask_hint = QLabel(t("Paint over the area to change (right-click erases, "
                                  "Ctrl + wheel sizes the brush). Nothing painted "
                                  "means the whole picture."))
        self.mask_hint.setObjectName("Hint")
        self.mask_hint.setWordWrap(True)
        col.addWidget(self.mask_hint)

        self.name_mode.toggled.connect(self._on_mask_mode)
        if self.tool.name_first:
            self.name_mode.setChecked(True)
        self._on_mask_mode(self.name_mode.isChecked())
        return box

    # ---------------------------------------------------------------- events
    def _update_dependent(self, *_):
        for f, widget, hint in self._dependent:
            key, wanted = f.show_when
            visible = self._inputs[key].currentData() == wanted
            widget.setVisible(visible)
            heading = widget.property("heading")
            if heading is not None:
                heading.setVisible(visible)
            if hint is not None:
                hint.setVisible(visible)

    def _set_engine(self, engine: str) -> None:
        self.engine = engine
        for f in self.tool.fields:
            if f.engines:
                self._inputs[f.key].setVisible(engine in f.engines)
        self._refresh_status()

    def _update_slots(self) -> None:
        """Optional picture slots appear one at a time: the next empty one is
        shown once the one before it is filled, so ten slots do not fill the
        page before anyone has added a picture."""
        if not self.tool.optional_images:
            return
        previous_filled = True
        for zone in self._zones.values():
            zone.setVisible(previous_filled or bool(zone.path()))
            previous_filled = bool(zone.path())

    def _on_image(self, key: str, path: str) -> None:
        self._update_slots()
        if key == "image_in" and self.canvas is not None:
            self.canvas.set_photo(path)
            self.canvas.set_brush_size(self.brush_size.value())
            if path:
                self.tabs.setCurrentWidget(self.canvas)

    def _on_painted(self, painted: bool) -> None:
        pass

    def _on_mask_mode(self, by_name: bool) -> None:
        # A tool that names the thing in one of its own fields uses that
        # field; a second box asking the same would only disagree with it.
        self.mask_name.setVisible(by_name and not self.tool.mask_from_field)
        self.name_tools.setVisible(by_name)
        self.brush_row.setVisible(not by_name)
        self.mask_buttons.setVisible(not by_name)
        if by_name:
            hint = t("SAM 3.1 finds everything matching the name. Not sure what to call "
                     "it? Press Find objects and pick one from the list.")
        elif self.tool.paint_hint:
            hint = t(self.tool.paint_hint)
        elif self.tool.mask_required:
            hint = t("Paint over the thing (right-click erases, Ctrl + wheel sizes the "
                     "brush).")
        else:
            hint = t("Paint over the area to change (right-click erases, Ctrl + wheel "
                     "sizes the brush). Nothing painted means the whole picture.")
        self.mask_hint.setText(hint)

    # -- naming the area ------------------------------------------------------
    def _name_text(self) -> str:
        if self.tool.mask_from_field:
            return self._inputs[self.tool.mask_from_field].text().strip()
        return self.mask_name.text().strip()

    def _pick_name(self, name: str) -> None:
        if self.tool.mask_from_field:
            self._inputs[self.tool.mask_from_field].setText(name)
        else:
            self.mask_name.setText(name)

    def _find_objects(self) -> None:
        photo = self._zones["image_in"].path()
        if not photo:
            self.state.setText(t("Add a picture first."))
            return
        if self.helper is None:
            return
        self.find_button.setEnabled(False)
        self.state.setText(t("Looking at the picture…"))

        def done(names: list) -> None:
            self.find_button.setEnabled(True)
            self.found.clear()
            self.found.addItems(names)
            self.found.setVisible(bool(names))
            self.state.setText(t("Click one to use it, or type your own.") if names
                               else t("Nothing found - type a name instead."))

        def failed(message: str) -> None:
            self.find_button.setEnabled(True)
            self.state.setText(message)

        engine = self.engine if self.engine in ("qwen", "klein") else "qwen"
        self.helper(lambda client, wd: edit.find_objects(client, wd, engine, photo),
                    done, failed)

    def _show_mask(self) -> None:
        photo = self._zones["image_in"].path()
        name = self._name_text()
        if not photo or not name or self.helper is None or self.canvas is None:
            self.state.setText(t("Add a picture and a name first."))
            return
        self.show_mask_button.setEnabled(False)
        self.state.setText(t("SAM 3.1 is looking for {name}…", name=name))
        folder = Path(self.cfg.output_dir()) / "masks"

        def done(path) -> None:
            self.show_mask_button.setEnabled(True)
            if self.canvas.load_mask(str(path)):
                # Now a painted mask: what you see is exactly what is sent, and
                # the brush can add or take away from it.
                self.paint_mode.setChecked(True)
                self.tabs.setCurrentWidget(self.canvas)
                self.state.setText(t("This is what SAM 3.1 found. Touch it up with the "
                                     "brush, or run as it is."))
            else:
                self.state.setText(t("The mask did not match the picture's size."))

        def failed(message: str) -> None:
            self.show_mask_button.setEnabled(True)
            self.state.setText(message)

        self.helper(lambda client, wd: edit.preview_mask(client, wd, photo, name, folder),
                    done, failed)

    def _show_result(self, path: str) -> None:
        before = self._zones["image_in"].path() if "image_in" in self._zones else ""
        self.compare.set_pair(before, path)
        self.tabs.setCurrentWidget(self.compare)
        self.use_button.setEnabled(bool(path))

    def _send_menu(self) -> None:
        path = self.results.current_path()
        if not path:
            return
        menu = QMenu(self)
        for tool in TOOLS:
            action = menu.addAction(f"{tool.icon}  {t(tool.title)}")
            action.triggered.connect(lambda _=False, k=tool.key: self.send_to.emit(k, path))
        menu.exec(self.use_button.mapToGlobal(self.use_button.rect().bottomLeft()))

    # ------------------------------------------------------------- answers
    def values(self) -> dict:
        out = {}
        for f in self.tool.fields:
            widget = self._inputs[f.key]
            if f.kind == "text":
                out[f.key] = widget.toPlainText()
            elif f.kind == "line":
                out[f.key] = widget.text()
            elif f.kind == "choice":
                out[f.key] = widget.currentData()
            elif f.kind == "multi":
                out[f.key] = [box.property("value") for box in widget.findChildren(QCheckBox)
                              if box.isChecked()]
            elif f.kind == "slider":
                out[f.key] = widget.value()
            elif f.kind == "switch":
                out[f.key] = widget.isChecked()
        return out

    def set_values(self, values: dict) -> None:
        for f in self.tool.fields:
            if f.key not in values:
                continue
            value, widget = values[f.key], self._inputs[f.key]
            if f.kind == "text":
                widget.setPlainText(str(value))
            elif f.kind == "line":
                widget.setText(str(value))
            elif f.kind == "choice":
                widget.setCurrentIndex(max(0, widget.findData(value)))
            elif f.kind == "multi":
                for box in widget.findChildren(QCheckBox):
                    box.setChecked(box.property("value") in (value or []))
            elif f.kind == "slider":
                widget.set_value(float(value))
            elif f.kind == "switch":
                widget.setChecked(bool(value))

    def set_image(self, key: str, path: str) -> None:
        if key in self._zones:
            self._zones[key].set_path(path)

    def load_recipe(self, data: dict) -> None:
        engine = data.get("engine")
        if engine in self.tool.engines and len(self.tool.engines) > 1:
            for button in self._engine_group.buttons():
                if button.text() == ENGINE_LABELS[engine]:
                    button.setChecked(True)
        self.set_values({**defaults(self.tool), **(data.get("values") or {})})
        for key, path in (data.get("images") or {}).items():
            if path and Path(path).is_file():
                self.set_image(key, path)
        if self.canvas is not None:
            if data.get("mask_text"):
                self.name_mode.setChecked(True)
                self.mask_name.setText(data["mask_text"])
            else:
                self.paint_mode.setChecked(True)
                if data.get("mask_file"):
                    self.canvas.load_mask(data["mask_file"])
        if data.get("seed"):
            self.lock_seed.setChecked(True)
            self.seed.setValue(int(data["seed"]) % (2 ** 31 - 1) or 1)

    def request(self) -> edit.Request:
        images = {key: zone.path() for key, zone in self._zones.items()}
        mask_file, mask_text = "", ""
        if self.canvas is not None:
            if self.name_mode.isChecked():
                mask_text = self._name_text()
            elif self.canvas.has_paint():
                folder = Path(self.cfg.output_dir()) / "masks"
                mask_file = str(self.canvas.save_mask(
                    folder / f"{self.tool.key}_{random.randint(0, 10 ** 9):09d}.png"))
        status = self.status
        return edit.Request(
            tool=self.tool,
            engine=self.engine,
            images=images,
            values=self.values(),
            mask_file=mask_file,
            mask_text=mask_text,
            seed=self.seed.value() if self.lock_seed.isChecked() else None,
            skip_loras=tuple(status.missing_loras) if status else (),
            model_overrides=dict(self.cfg.get("model_overrides") or {}),
            renames=dict(status.renames) if status else {},
        )

    # ----------------------------------------------------------------- run
    def _run(self) -> None:
        if self._busy:
            return
        req = self.request()
        problem = edit.check(req)
        if not problem and req.mask_text and self.status and not self.status.can_mask_by_name:
            problem = t("Mask by name needs SAM 3.1. Paint the area instead, or run "
                        "EasyAIEdit Setup to add it.")
        if problem:
            self.state.setText(problem)
            return
        self._last_request = req
        self.run_requested.emit(req)

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.run_button.setEnabled(not busy and self._runnable())
        self.stop_button.setEnabled(busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setValue(0)
            self.compare.set_message(t("Working…"))
            self.tabs.setCurrentWidget(self.compare)

    def on_progress(self, pct: int, text: str) -> None:
        self.progress.setValue(pct)
        self.state.setText(text)

    def on_preview(self, data: bytes) -> None:
        self.compare.show_bytes(data)

    def on_finished(self, paths: list) -> None:
        req = self._last_request
        seed = req.seed if req else None
        self.state.setText(t("Done. Seed {seed}.", seed=seed) if seed else t("Done."))
        if seed and not self.lock_seed.isChecked():
            self.seed.setValue(int(seed) % (2 ** 31 - 1) or 1)
        for path in paths:
            self.results.add(path)
        if paths:
            self._show_result(str(paths[-1]))

    def on_failed(self, message: str) -> None:
        self.state.setText(message)
        self.compare.set_message(message)

    # -------------------------------------------------------------- status
    def set_status(self, survey: preflight.Survey | None) -> None:
        self._survey = survey
        self._refresh_status()

    def _runnable(self) -> bool:
        return self.status is not None and self.status.runnable

    def _refresh_status(self) -> None:
        survey = getattr(self, "_survey", None)
        self.status = survey.get(self.tool.key, self.engine) if survey else None
        if self.status is None:
            self.notice.setText(t("Waiting for the AI engine…"))
        else:
            self.notice.setText(self.status.summary())
        self.run_button.setEnabled(not self._busy and self._runnable())
        if self.canvas is not None and self.status is not None:
            self.name_mode.setEnabled(self.status.can_mask_by_name)
            if not self.status.can_mask_by_name and self.name_mode.isChecked():
                self.paint_mode.setChecked(True)
