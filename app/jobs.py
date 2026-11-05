"""Background workers, so the window never freezes.

* :class:`EngineWorker` - probes for ComfyUI and starts it if needed.
* :class:`EditWorker` - runs one edit through app.edit.run.
* :class:`CheckWorker` - reads /object_info and checks every workflow.

Nothing here touches a widget; everything goes out through signals.
"""
from __future__ import annotations

import traceback

from PySide6.QtCore import QThread, Signal

from app import edit, preflight
from app.comfy.client import ComfyClient, ComfyError, PromptRejected
from app.comfy.launcher import ComfyLauncher
from app.i18n import t


class EngineWorker(QThread):
    """Gets ComfyUI running without blocking the interface."""

    status = Signal(str)
    done = Signal(bool, str)      # ok, message

    def __init__(self, launcher: ComfyLauncher, auto_launch: bool, parent=None):
        super().__init__(parent)
        self.launcher = launcher
        self.auto_launch = auto_launch
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            result = self.launcher.ensure_running(
                auto_launch=self.auto_launch,
                on_status=self.status.emit,
                should_stop=lambda: self._cancelled,
            )
            self.done.emit(result.ok, result.message)
        except Exception as e:                  # never let a thread die silently
            traceback.print_exc()
            self.done.emit(False, t("Could not start the AI engine:\n{error}", error=e))


class CheckWorker(QThread):
    """Asks ComfyUI what it has, off the interface thread."""

    done = Signal(object)         # preflight.Survey

    def __init__(self, client: ComfyClient, workflow_dir, parent=None):
        super().__init__(parent)
        self.client = client
        self.workflow_dir = workflow_dir

    def run(self) -> None:
        try:
            self.done.emit(preflight.survey(self.client, self.workflow_dir))
        except Exception as e:
            traceback.print_exc()
            self.done.emit(preflight.Survey(error=str(e)))


class EditWorker(QThread):
    """Runs a single edit end to end."""

    progress = Signal(int, str)
    preview = Signal(bytes)
    finished_ok = Signal(list)        # [Path]
    failed = Signal(str)

    def __init__(self, client: ComfyClient, request: edit.Request, workflow_dir,
                 output_dir, timeout: int, parent=None):
        super().__init__(parent)
        self.client = client
        self.request = request
        self.workflow_dir = workflow_dir
        self.output_dir = output_dir
        self.timeout = timeout
        self._stop = False

    def stop(self) -> None:
        self._stop = True
        self.client.interrupt()

    def run(self) -> None:
        try:
            saved = edit.run(
                self.client, self.request, self.workflow_dir, self.output_dir,
                on_progress=lambda pct, text: self.progress.emit(pct, t(text)),
                on_preview=self.preview.emit,
                should_stop=lambda: self._stop,
                timeout=self.timeout,
            )
            if self._stop:
                self.failed.emit(t("Stopped."))
            else:
                self.finished_ok.emit(saved)
        except PromptRejected as e:
            self.failed.emit(preflight.explain_rejection(e))
        except (ComfyError, edit.EditError) as e:
            self.failed.emit(str(e))
        except Exception as e:
            traceback.print_exc()
            self.failed.emit(t("Something went wrong: {error}", error=e))


class CallWorker(QThread):
    """One small job on the engine - Find objects, Show mask - off the
    interface thread. ``work(client, workflow_dir)`` returns the result."""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, client: ComfyClient, workflow_dir, work, parent=None):
        super().__init__(parent)
        self.client = client
        self.workflow_dir = workflow_dir
        self.work = work

    def run(self) -> None:
        try:
            self.done.emit(self.work(self.client, self.workflow_dir))
        except PromptRejected as e:
            self.failed.emit(preflight.explain_rejection(e))
        except (ComfyError, edit.EditError) as e:
            self.failed.emit(str(e))
        except Exception as e:
            traceback.print_exc()
            self.failed.emit(t("Something went wrong: {error}", error=e))
