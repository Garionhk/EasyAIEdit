"""The settings file left beside every picture, and reading it back.

``2026-10-30_181500_edit_spot.png`` gets ``2026-10-30_181500_edit_spot.json``
holding the tool, engine, seed, answers and the source pictures. Ctrl+O in the
window loads one and puts every control back, so a good result can be made
again, or nudged.
"""
from __future__ import annotations

import json
from pathlib import Path

from app import __version__

SUFFIX = ".json"


def path_for(picture: Path | str) -> Path:
    return Path(picture).with_suffix(SUFFIX)


def to_dict(req, seconds: float = 0.0, text: str = "") -> dict:
    data = {
        "program": f"EasyAIEdit {__version__}",
        "tool": req.tool.key,
        "engine": req.engine,
        "seed": req.seed,
        "values": req.values,
        "images": req.images,
        "mask_file": req.mask_file,
        "mask_text": req.mask_text,
        "prompt": req.tool.prompt(req.values),
        "seconds": round(seconds, 1),
    }
    if text:
        data["generated_text"] = text
    return data


def save(picture: Path, req, seconds: float = 0.0, text: str = "") -> Path:
    target = path_for(picture)
    try:
        target.write_text(json.dumps(to_dict(req, seconds, text), indent=2,
                                     ensure_ascii=False),
                          encoding="utf-8")
    except OSError as e:
        print(f"[recipe] could not write {target}: {e}")
    return target


def load(path: Path | str) -> dict:
    """A recipe, from the .json itself or from the picture beside it."""
    path = Path(path)
    if path.suffix.lower() != SUFFIX:
        path = path_for(path)
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or "tool" not in data:
        raise ValueError(f"{path.name} is not an EasyAIEdit settings file.")
    return data
