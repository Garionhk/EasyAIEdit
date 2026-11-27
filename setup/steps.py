"""What the installer actually does, in order.

Follows EasyAI's setup/steps.py: a list of steps, each of which checks whether
its work is already done before doing any of it. That matters more here than it
looks, because the expensive step - Qwen Image 2.1 alone is 17 GB - is exactly
the one somebody with EasyAI is most likely to already have.

Nothing here touches Qt. The interface drives it through callbacks, so the same
sequence can be run from a terminal or a test.
"""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from app.comfy import objectinfo
from app.comfy.client import ComfyClient
from app.i18n import t
from app import COMFYUI_VERSION, version_tuple
from app.paths import APP_FOLDER, resource_dir
from app.setup import nodes as node_setup
from setup import models as model_setup
from setup.download import Cancelled, DownloadError, free_space

#: The program itself, its workflows and room to spare. Models are added on
#: top, counted from what is actually missing.
NEEDED_BYTES = 1 * 1024 ** 3

#: What tells us a folder really is an EasyAI installation.
#:
#: EasyAI's own program file, and nothing else. settings.json was tried first
#: and is worse than useless: *this* program has one of those too, so the guess
#: happily proposed EasyAIEdit's own folder as the place to install into.
#: A fresh unzip always has the exe; a source checkout has EasyAI.py.
EASYAI_MARKERS = ("EasyAI.exe", "EasyAI.py")

#: The files that make up the program, taken out of the installer's own bundle.
APP_EXE = "EasyAIEdit.exe"
SETUP_EXE = "EasyAIEdit Setup.exe"


class SetupError(Exception):
    """Something that stops the install, phrased for a person."""


@dataclass
class Report:
    done: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failed


@dataclass
class Choices:
    """What the user picked on the first screen."""
    easyai_dir: Path
    #: Model groups from setup/catalog.json: "qwen", "klein", "loras", "sam3".
    model_groups: tuple[str, ...] = ("qwen", "loras", "sam3")
    #: A Hugging Face access token, for the gated FLUX 3 Klein files.
    hf_token: str = ""


def looks_like_easyai(folder: Path | str) -> bool:
    """Is this an EasyAI installation, rather than some other folder?

    Checked because the alternative is scattering our files into whatever
    folder happened to be typed, and because a wrong answer here is the one
    mistake in this installer that leaves a mess somebody has to clean up.
    """
    folder = Path(folder)
    if not folder.is_dir():
        return False
    return any((folder / marker).exists() for marker in EASYAI_MARKERS)


def guess_easyai_dir() -> Path | None:
    """Where EasyAI probably is.

    The installer's own folder first: the normal way to run this is to put it
    beside EasyAI.exe and double-click it, and then the answer is simply "here".
    """
    import sys

    candidates = [Path(sys.executable).parent, Path.cwd()]
    for base in (Path.home() / "Desktop", Path.home(), Path("C:/"), Path("D:/")):
        candidates += [base / "EasyAI", base / "AI" / "EasyAI"]

    for candidate in candidates:
        try:
            if looks_like_easyai(candidate):
                return candidate
        except OSError:
            continue
    return None


def read_easyai_settings(easyai_dir: Path) -> dict:
    """EasyAI's ComfyUI details, or an empty dict.

    Read-only. EasyAI's settings file is never written to - the two programs
    share a ComfyUI, not a configuration.
    """
    try:
        # utf-8-sig: EasyAI's settings file may carry a byte-order mark if
        # anyone has edited it in Notepad, and reading it as plain utf-8 would
        # quietly lose the ComfyUI location we came here for.
        with open(Path(easyai_dir) / "settings.json", "r",
                  encoding="utf-8-sig") as f:
            stored = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(stored, dict):
        return {}
    return {key: stored[key] for key in
            ("comfyui_dir", "comfyui_launcher", "comfyui_server")
            if stored.get(key)}


def installed_comfyui_version(comfyui_dir: Path | str) -> str:
    """The version of the ComfyUI in this folder, read from its own file."""
    root = Path(comfyui_dir)
    for candidate in (root / "ComfyUI" / "comfyui_version.py", root / "comfyui_version.py"):
        try:
            text = candidate.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            if line.strip().startswith("__version__"):
                return line.split("=", 1)[1].strip().strip("\"'")
    return ""


def custom_nodes_dir(comfyui_dir: Path | str) -> Path:
    """Where add-ons live inside a portable ComfyUI.

    The portable layout nests a second ComfyUI folder inside the one the
    launcher sits in. A source checkout does not, so both are accepted. Same
    rule as app/config.py, deliberately duplicated rather than imported: this
    runs before there is a Config to ask.
    """
    root = Path(comfyui_dir)
    nested = root / "ComfyUI" / "custom_nodes"
    if nested.parent.is_dir():
        return nested
    return root / "custom_nodes"


class Installer:
    """One installation attempt."""

    def __init__(self, choices: Choices, on_say=None, on_progress=None,
                 should_stop=None):
        self.choices = choices
        self.easyai_dir = Path(choices.easyai_dir)
        self.data_dir = self.easyai_dir / APP_FOLDER
        self._say_cb = on_say
        self._progress_cb = on_progress
        self._stop = should_stop or (lambda: False)
        self.report = Report()
        self.settings: dict = {}

    # -- talking to the interface -----------------------------------------
    def _say(self, message: str) -> None:
        print(f"[setup] {message}")
        if self._say_cb:
            self._say_cb(message)

    def _progress(self, progress) -> None:
        if self._progress_cb:
            self._progress_cb(progress)

    # -- the sequence ------------------------------------------------------
    def run(self) -> Report:
        steps = (
            (t("Checking the folder"), self.check_folder),
            (t("Checking disk space"), self.check_space),
            (t("Installing the program"), self.install_program),
            (t("Reading EasyAI's settings"), self.read_settings),
            (t("Installing the ComfyUI add-ons"), self.install_nodes),
            (t("Fetching the models"), self.install_models),
            (t("Writing the settings"), self.write_settings),
        )

        for index, (title, step) in enumerate(steps, start=1):
            if self._stop():
                self.report.failed.append(t("Stopped."))
                break
            self._say("")
            self._say(f"[{index}/{len(steps)}] {title}")
            try:
                step()
            except Cancelled:
                self.report.failed.append(t("Stopped."))
                break
            except SetupError as e:
                # The folder and space checks are the only fatal ones: nothing
                # after them can work if they fail.
                self._say(f"  !! {e}")
                self.report.failed.append(str(e))
                break
            except (DownloadError, OSError) as e:
                # Everything else carries on. A machine that cannot reach
                # GitHub should still end up with a working program pointed at
                # ComfyUI, and be told exactly what is missing.
                self._say(f"  !! {e}")
                self.report.failed.append(f"{title}: {e}")

        return self.report

    # -- 1. the folder -----------------------------------------------------
    def check_folder(self) -> None:
        if not looks_like_easyai(self.easyai_dir):
            raise SetupError(t(
                "{folder} does not look like an EasyAI installation - there is "
                "no EasyAI.exe or settings.json in it.\n\nChoose the folder "
                "EasyAI.exe is in.", folder=self.easyai_dir))
        self._say(t("  found EasyAI in {folder}", folder=self.easyai_dir))

    # -- 2. space ----------------------------------------------------------
    def check_space(self) -> None:
        wanted = NEEDED_BYTES
        where = self.easyai_dir
        comfyui = read_easyai_settings(self.easyai_dir).get("comfyui_dir")
        if comfyui and self.choices.model_groups:
            root = model_setup.models_root(comfyui)
            todo = model_setup.missing(
                model_setup.models_in(list(self.choices.model_groups)), root)
            wanted += sum(m.bytes for m in todo)
            if root.is_dir():
                where = root
        available = free_space(where)
        self._say(t("  {free} GB free, about {need} GB needed",
                    free=f"{available / 1024 ** 3:.0f}",
                    need=f"{wanted / 1024 ** 3:.0f}"))
        if available < wanted:
            raise SetupError(t(
                "There is not enough room on that drive: {free} GB free, and "
                "about {need} GB is needed.",
                free=f"{available / 1024 ** 3:.0f}",
                need=f"{wanted / 1024 ** 3:.0f}"))

    # -- 3. the program ----------------------------------------------------
    def install_program(self) -> None:
        """Put the exe beside EasyAI's, and our own files one level down."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "output").mkdir(exist_ok=True)
        workflows = self.data_dir / "workflows"
        workflows.mkdir(exist_ok=True)

        source = resource_dir() / APP_EXE
        target = self.easyai_dir / APP_EXE
        if source.is_file():
            shutil.copy2(source, target)
            self._say(t("  {name} installed", name=APP_EXE))
            self.report.done.append(APP_EXE)
        elif target.is_file():
            self._say(t("  {name} is already here", name=APP_EXE))
            self.report.skipped.append(APP_EXE)
        else:
            # Running the installer from source, where there is no built exe to
            # copy. Everything else still applies, so this is worth saying
            # rather than failing over.
            self._say(t("  no built {name} to install (running from source)",
                        name=APP_EXE))
            self.report.skipped.append(APP_EXE)

        self._install_self()

        shipped = resource_dir() / "workflows"
        if not shipped.is_dir():
            raise SetupError(t("The workflow files are missing from this "
                               "installer, so they cannot be installed."))
        # Replaced every time: a newer installer brings fixed workflows, and
        # these are the program's files, not the user's.
        shutil.copytree(shipped, workflows, dirs_exist_ok=True)
        self._say(t("  the workflows are in place"))

    def _install_self(self) -> None:
        """Leave a copy of the installer in the folder too.

        Both programs then sit together, and the setup can be run again later -
        to add the prompt helper that was unticked the first time, or to put the
        add-ons back after a ComfyUI reinstall. Copying the running exe is safe
        on Windows: a running image can be read, just not written to.
        """
        import sys

        if not getattr(sys, "frozen", False):
            return
        source = Path(sys.executable)
        target = self.easyai_dir / SETUP_EXE
        try:
            if target.resolve() == source.resolve():
                return                    # already running from there
            shutil.copy2(source, target)
            self._say(t("  {name} installed", name=SETUP_EXE))
        except (OSError, shutil.SameFileError):
            # Not worth failing an otherwise complete install over.
            self._say(t("  (could not leave a copy of the installer here)"))

    # -- 4. EasyAI's settings ---------------------------------------------
    def read_settings(self) -> None:
        self.settings = read_easyai_settings(self.easyai_dir)
        if self.settings.get("comfyui_dir"):
            self._say(t("  ComfyUI is at {path}",
                        path=self.settings["comfyui_dir"]))
            version = installed_comfyui_version(self.settings["comfyui_dir"])
            if version:
                self._say(t("  ComfyUI version {version}", version=version))
            if version and version_tuple(version) < version_tuple(COMFYUI_VERSION):
                # Not fatal: most tools still run. Find objects and Outpaint need
                # nodes ComfyUI only gained later, and preflight will say so.
                message = t("ComfyUI is {have}, older than the {want} EasyAIEdit is "
                            "made for. Update it with EasyAI Setup.",
                            have=version, want=COMFYUI_VERSION)
                self._say(f"  !! {message}")
                self.report.failed.append(message)
        else:
            # Not fatal. The program asks for it on first run, and its Settings
            # window tests the answer as it is typed.
            self._say(t("  EasyAI has not been set up yet, so ComfyUI's "
                        "location will be asked for on first run."))
            self.report.skipped.append("comfyui_dir")

    # -- 5. the add-ons ----------------------------------------------------
    def install_nodes(self) -> None:
        comfyui = self.settings.get("comfyui_dir")
        if not comfyui:
            self._say(t("  skipped: ComfyUI's location is not known yet"))
            self.report.skipped.append("add-ons")
            return

        folder = custom_nodes_dir(comfyui)
        if not folder.parent.is_dir():
            raise SetupError(t(
                "ComfyUI does not seem to be at {path}. The add-ons can be "
                "installed later from inside the program.", path=comfyui))

        # Ask the server what it already has, when it is running. When it is
        # not, folder_for() still recognises an add-on under any of its names.
        caps = objectinfo.Capabilities()
        server = self.settings.get("comfyui_server", "127.0.0.1:8188")
        client = ComfyClient(server)
        if client.is_alive(timeout=2.0):
            caps = objectinfo.fetch(client)

        statuses = node_setup.survey(caps, folder)
        report = node_setup.Installer(
            folder, python=self._embedded_python(comfyui),
            on_say=lambda m: self._say(f"  {m}"),
            should_stop=self._stop).run(statuses)

        self.report.done += report.done
        self.report.skipped += report.skipped
        self.report.failed += report.failed
        if report.done:
            self._say(t("  ComfyUI must be restarted before it sees them."))

    @staticmethod
    def _embedded_python(comfyui_dir: str) -> Path | None:
        candidate = Path(comfyui_dir) / "python_embeded" / "python.exe"
        return candidate if candidate.is_file() else None

    # -- 6. the models -----------------------------------------------------
    def install_models(self) -> None:
        comfyui = self.settings.get("comfyui_dir")
        if not comfyui:
            self._say(t("  skipped: ComfyUI's location is not known yet"))
            self.report.skipped.append(t("models"))
            return
        if not self.choices.model_groups:
            self._say(t("  skipped, as asked"))
            return
        root = model_setup.models_root(comfyui)
        wanted = model_setup.models_in(list(self.choices.model_groups))
        todo = model_setup.missing(wanted, root)
        for model in wanted:
            if model not in todo:
                self.report.skipped.append(model.filename)
        if not todo:
            self._say(t("  every model is already here"))
            return
        for model in todo:
            if self._stop():
                raise Cancelled()
            if model.gated and not self.choices.hf_token:
                message = t("{name} needs a Hugging Face token (FLUX 3 Klein is "
                            "gated): accept the licence on its page, then paste a "
                            "token into this window.", name=model.filename)
                self._say(f"  !! {message}")
                self.report.failed.append(message)
                continue
            size = f"({model.bytes / 1024 ** 3:.1f} GB)" if model.bytes else ""
            self._say(t("  fetching {name} {size}", name=model.filename, size=size))
            try:
                model_setup.fetch(model, root, token=self.choices.hf_token,
                                  on_progress=self._progress, should_stop=self._stop)
                self.report.done.append(model.filename)
            except DownloadError as e:
                self._say(f"  !! {e}")
                self.report.failed.append(f"{model.filename}: {e}")

    # -- 7. our settings ---------------------------------------------------
    def write_settings(self) -> None:
        """Seed EasyAIEdit's own settings.json.

        Merged into whatever is already there rather than replacing it: running
        the installer a second time must not throw away someone's choices.
        """
        path = self.data_dir / "settings.json"
        current: dict = {}
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                current = loaded
        except (OSError, json.JSONDecodeError):
            pass

        for key, value in self.settings.items():
            current.setdefault(key, value)

        current.setdefault("workflow_dir", str(self.data_dir / "workflows"))
        current.setdefault("output_dir", str(self.data_dir / "output"))

        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(current, f, indent=2, ensure_ascii=False)
        os.replace(temporary, path)
        self._say(t("  settings written to {path}", path=path))


def summarise(report: Report, choices: Choices) -> str:
    """What to show when it is over."""
    lines = []
    if report.done:
        lines.append(t("Installed: {things}", things=", ".join(report.done)))
    if report.skipped:
        lines.append(t("Already there: {things}",
                       things=", ".join(report.skipped)))
    if report.failed:
        lines.append("")
        lines.append(t("These did not work:"))
        lines += [f"  • {problem}" for problem in report.failed]
        lines.append("")
        lines.append(t("The program will still start, and will offer to finish "
                       "the missing pieces itself."))
    else:
        lines.append("")
        lines.append(t("Done. EasyAIEdit.exe is in {folder}.",
                       folder=choices.easyai_dir))
    return "\n".join(lines)
