"""The EasyAIEdit window.

EasyAI Studio's shape: a left-hand list of tools and a page for each. A photo
editor is a workbench you come back to for one job at a time, and the list
doubles as the menu of what the program can do.

The window owns the engine (starting ComfyUI, checking what it has, running
one edit at a time); the pages only ask.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from app import VERSION_LABEL, i18n, recipe
from app.comfy.client import ComfyClient
from app.comfy.launcher import ComfyLauncher
from app.i18n import t
from app.jobs import CallWorker, CheckWorker, EditWorker, EngineWorker
from app.tools import BY_KEY, TOOLS
from app.ui import theme
from app.ui.tool_page import ToolPage
from app.ui.widgets import open_folder


class MainWindow(QMainWindow):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.client = ComfyClient(cfg.server)
        self.launcher = ComfyLauncher(cfg.get("comfyui_dir"), cfg.get("comfyui_launcher"),
                                      self.client, timeout=int(cfg.get("launch_timeout")))
        self.engine_ok = False
        self.survey = None
        self._engine_worker: EngineWorker | None = None
        self._check_worker: CheckWorker | None = None
        self._job: EditWorker | None = None
        self._job_page: ToolPage | None = None
        self._calls: set[CallWorker] = set()
        self.pages: dict[str, ToolPage] = {}

        self.setWindowTitle(f"EasyAIEdit  ·  {VERSION_LABEL}")
        self.resize(1360, 860)
        self.setMinimumSize(1080, 680)
        icon = theme.app_icon()
        if icon:
            self.setWindowIcon(icon)
        self._build()
        self._menus()
        geometry = cfg.get("window_geometry")
        if geometry:
            self.restoreGeometry(QByteArray.fromHex(geometry.encode()))

        self._vram_timer = QTimer(self)
        self._vram_timer.timeout.connect(self._show_vram)
        self._vram_timer.start(6000)

    # ----------------------------------------------------------------- build
    def _build(self) -> None:
        shell = QWidget()
        row = QHBoxLayout(shell)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        rail = QWidget()
        rail.setFixedWidth(232)
        rail.setStyleSheet(f"background:{theme.SURFACE};")
        rail_col = QVBoxLayout(rail)
        rail_col.setContentsMargins(14, 18, 14, 14)
        rail_col.setSpacing(10)
        title = QLabel("EasyAIEdit")
        title.setObjectName("Big")
        rail_col.addWidget(title)
        subtitle = QLabel(t("Photo edits with Qwen Image 2.1 and FLUX 3 Klein"))
        subtitle.setObjectName("Hint")
        subtitle.setWordWrap(True)
        rail_col.addWidget(subtitle)
        rail_col.addSpacing(8)

        self.nav = QListWidget()
        self.nav.setSpacing(2)
        rail_col.addWidget(self.nav, 1)

        self.engine_label = QLabel(t("AI engine: starting…"))
        self.engine_label.setObjectName("Hint")
        self.engine_label.setWordWrap(True)
        rail_col.addWidget(self.engine_label)
        self.retry_button = QPushButton(t("Check again"))
        self.retry_button.clicked.connect(self.start)
        rail_col.addWidget(self.retry_button)

        caption = QLabel(t("Language"))
        caption.setObjectName("Heading")
        rail_col.addWidget(caption)
        self.language = QComboBox()
        for code, name in i18n.available().items():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(i18n.current())))
        self.language.currentIndexChanged.connect(self._change_language)
        rail_col.addWidget(self.language)
        row.addWidget(rail)

        self.stack = QStackedWidget()
        row.addWidget(self.stack, 1)
        for tool in TOOLS:
            page = ToolPage(tool, self.cfg)
            page.run_requested.connect(lambda req, p=page: self._run(p, req))
            page.stop_requested.connect(self._stop)
            page.send_to.connect(self._send_to)
            page.helper = self._call
            page.set_status(self.survey)
            self.pages[tool.key] = page
            item = QListWidgetItem(f"{tool.icon}   {t(tool.title)}")
            item.setSizeHint(QSize(0, 40))
            self.nav.addItem(item)
            self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        keys = [tool.key for tool in TOOLS]
        last = self.cfg.get("last_tool")
        self.nav.setCurrentRow(keys.index(last) if last in keys else 0)
        self.setCentralWidget(shell)

    def _menus(self) -> None:
        file_menu = self.menuBar().addMenu(t("File"))
        open_action = QAction(t("Open settings from a result…"), self)
        open_action.setShortcut(QKeySequence.Open)
        open_action.triggered.connect(self._open_recipe)
        file_menu.addAction(open_action)
        folder = QAction(t("Open the output folder"), self)
        folder.triggered.connect(lambda: open_folder(self.cfg.output_dir()))
        file_menu.addAction(folder)
        file_menu.addSeparator()
        quit_action = QAction(t("Quit"), self)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

    # ---------------------------------------------------------------- engine
    def start(self) -> None:
        """Find or start ComfyUI, then check what each tool needs."""
        if self._engine_worker and self._engine_worker.isRunning():
            return
        self.engine_ok = False
        self.engine_label.setText(t("AI engine: starting…"))
        self._engine_worker = EngineWorker(self.launcher, bool(self.cfg.get("auto_launch")), self)
        self._engine_worker.status.connect(lambda s: self.engine_label.setText(t(s)))
        self._engine_worker.done.connect(self._on_engine)
        self._engine_worker.start()

    def _on_engine(self, ok: bool, message: str) -> None:
        self.engine_ok = ok
        if not ok:
            self.engine_label.setText(t(message))
            self._set_survey(None)
            return
        self.engine_label.setText(t("AI engine: checking models…"))
        self._check_worker = CheckWorker(self.client, self.cfg.workflow_dir(), self)
        self._check_worker.done.connect(self._on_survey)
        self._check_worker.start()

    def _on_survey(self, survey) -> None:
        if survey.error:
            self.engine_label.setText(survey.error)
        else:
            text = t("AI engine: ready ({server})", server=self.cfg.server)
            if survey.comfyui_version:
                text += f"  ·  ComfyUI {survey.comfyui_version}"
            note = survey.version_note()
            if note:
                text += "\n" + note
            self.engine_label.setText(text)
        self._set_survey(survey)

    def _set_survey(self, survey) -> None:
        self.survey = survey
        for page in self.pages.values():
            page.set_status(survey)

    def _show_vram(self) -> None:
        if not self.engine_ok or self._job is not None:
            return
        try:
            devices = self.client.system_stats().get("devices") or []
        except Exception:
            return
        if devices:
            free = devices[0].get("vram_free", 0) / 1024 ** 3
            total = devices[0].get("vram_total", 0) / 1024 ** 3
            self.statusBar().showMessage(
                t("Graphics memory free: {free:.1f} of {total:.1f} GB", free=free, total=total))

    # ------------------------------------------------------------------ jobs
    def _run(self, page: ToolPage, req) -> None:
        if self._job is not None:
            page.on_failed(t("Another edit is still running."))
            return
        self._job_page = page
        self._job = EditWorker(self.client, req, self.cfg.workflow_dir(),
                               self.cfg.output_dir(), int(self.cfg.get("job_timeout")), self)
        self._job.progress.connect(page.on_progress)
        self._job.preview.connect(page.on_preview)
        self._job.finished_ok.connect(page.on_finished)
        self._job.failed.connect(page.on_failed)
        self._job.finished.connect(self._job_done)
        for other in self.pages.values():
            other.set_busy(other is page)
            if other is not page:
                other.run_button.setEnabled(False)
        self._job.start()

    def _job_done(self) -> None:
        self._job = None
        self._job_page = None
        for page in self.pages.values():
            page.set_busy(False)

    def _call(self, work, done, failed) -> None:
        """Run a small engine job for a page (Find objects, Show mask)."""
        if not self.engine_ok:
            failed(t("The AI engine is not ready yet."))
            return
        worker = CallWorker(self.client, self.cfg.workflow_dir(), work, self)
        worker.done.connect(done)
        worker.failed.connect(failed)
        self._calls.add(worker)
        worker.finished.connect(lambda: self._calls.discard(worker))
        worker.start()

    def _stop(self) -> None:
        if self._job is not None:
            self._job.stop()

    def _send_to(self, tool_key: str, path: str) -> None:
        page = self.pages[tool_key]
        page.set_image("image_in", path)
        self.nav.setCurrentRow(list(self.pages).index(tool_key))

    def _open_recipe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, t("Open settings from a result"), str(self.cfg.output_dir()),
            t("Results (*.png *.json)"))
        if not path:
            return
        try:
            data = recipe.load(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "EasyAIEdit", str(e))
            return
        tool = BY_KEY.get(data.get("tool"))
        if tool is None:
            QMessageBox.warning(self, "EasyAIEdit", t("This result is from a tool this "
                                                       "version does not have."))
            return
        self.pages[tool.key].load_recipe(data)
        self.nav.setCurrentRow(list(self.pages).index(tool.key))

    # ------------------------------------------------------------- language
    def _change_language(self) -> None:
        code = self.language.currentData()
        if not code or code == i18n.current():
            return
        i18n.load(code)
        i18n.remember(code)
        QMessageBox.information(self, "EasyAIEdit",
                                t("The new language is used from the next start."))

    # ----------------------------------------------------------------- close
    def closeEvent(self, event) -> None:
        if self._job is not None:
            answer = QMessageBox.question(
                self, "EasyAIEdit", t("An edit is still running. Stop it and quit?"))
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            self._job.stop()
            self._job.wait(5000)
        keys = list(self.pages)
        self.cfg.set("last_tool", keys[self.nav.currentRow()] if self.nav.currentRow() >= 0 else "")
        page = self.pages.get(self.cfg.get("last_tool"))
        if page is not None:
            self.cfg.set("engine", page.engine)
        self.cfg.set("window_geometry", bytes(self.saveGeometry().toHex()).decode())
        self.cfg.save()
        if self.cfg.get("stop_engine_on_exit"):
            self.launcher.stop()
        super().closeEvent(event)
