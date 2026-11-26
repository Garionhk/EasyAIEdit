"""Make the release folder and zip from dist\\ - clean, ready to hand out.

    python tools/make_release.py

Writes ``EasyAIEdit V<version>\\`` and ``EasyAIEdit V<version>.zip`` beside the
project (both kept out of git). Takes only the program's own files: the two
exes, the README and licence, the workflows from the source tree, and an empty
output folder. Never a settings.json or anyone's results - dist\\ collects both
whenever the exe is run from there, and a settings file pointing at this
machine's folders would follow the program onto everyone else's.
"""
from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import __version__  # noqa: E402

EXES = ("EasyAIEdit.exe", "EasyAIEdit Setup.exe")
DOCS = ("README.md", "LICENSE-2.0.txt")


def main() -> int:
    name = f"EasyAIEdit V{__version__}"
    folder = ROOT / name
    archive = ROOT / f"{name}.zip"
    missing = [e for e in EXES if not (ROOT / "dist" / e).is_file()]
    if missing:
        print("Build first (Build EXE.bat): missing", ", ".join(missing))
        return 1

    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir()
    for exe in EXES:
        shutil.copy2(ROOT / "dist" / exe, folder / exe)
    for doc in DOCS:
        shutil.copy2(ROOT / doc, folder / doc)
    shutil.copytree(ROOT / "workflows", folder / "EasyAIEdit" / "workflows",
                    ignore=shutil.ignore_patterns(".DS_Store"))
    (folder / "EasyAIEdit" / "output").mkdir()

    archive.unlink(missing_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(folder.rglob("*")):
            arcname = path.relative_to(ROOT).as_posix() + ("/" if path.is_dir() else "")
            if path.is_dir():
                z.writestr(arcname, "")
            else:
                z.write(path, arcname)

    files = sum(1 for p in folder.rglob("*") if p.is_file())
    print(f"{folder.name}\\  {files} files")
    print(f"{archive.name}  {archive.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
