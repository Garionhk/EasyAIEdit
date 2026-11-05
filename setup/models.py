"""Which model files are missing from ComfyUI, and fetching them.

Read from setup/catalog.json. A file counts as present when it is on disk under
any of the folders ComfyUI reads for its kind (``clip`` and ``text_encoders``
are the same thing to ComfyUI, as are ``unet`` and ``diffusion_models``), in its
own subfolder or loose - EasyAI may have put it somewhere slightly different.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.paths import resource_dir
from setup.download import download

CATALOG = resource_dir() / "setup" / "catalog.json"

#: Folders ComfyUI treats as one.
ALIASES = {
    "clip": ("clip", "text_encoders"),
    "text_encoders": ("text_encoders", "clip"),
    "diffusion_models": ("diffusion_models", "unet"),
    "unet": ("unet", "diffusion_models"),
}


@dataclass
class Model:
    key: str
    dir: str
    name: str
    url: str
    bytes: int = 0
    sha256: str = ""
    gated: bool = False

    @property
    def filename(self) -> str:
        return self.name.replace("\\", "/").rsplit("/", 1)[-1]


def load_catalog(path: Path = CATALOG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def models_in(groups: list[str], catalog: dict | None = None) -> list[Model]:
    catalog = catalog or load_catalog()
    seen, out = set(), []
    for group in groups:
        for key in catalog["groups"].get(group, {}).get("models", []):
            if key in seen:
                continue
            seen.add(key)
            entry = catalog["models"][key]
            out.append(Model(key=key, dir=entry["dir"], name=entry["name"],
                             url=entry["url"], bytes=int(entry.get("bytes", 0)),
                             sha256=entry.get("sha256", ""),
                             gated=bool(entry.get("gated"))))
    return out


def models_root(comfyui_dir: Path | str) -> Path:
    """ComfyUI/models for the portable layout, models for a plain checkout."""
    root = Path(comfyui_dir)
    nested = root / "ComfyUI" / "models"
    return nested if nested.is_dir() else root / "models"


def target_for(model: Model, root: Path) -> Path:
    return root / model.dir / Path(model.name.replace("\\", "/"))


def present(model: Model, root: Path) -> Path | None:
    """Where this file already is, or None."""
    for folder in ALIASES.get(model.dir, (model.dir,)):
        base = root / folder
        exact = base / Path(model.name.replace("\\", "/"))
        if exact.is_file():
            return exact
        if base.is_dir():
            for found in base.rglob(model.filename):
                if found.is_file():
                    return found
    return None


def missing(models: list[Model], root: Path) -> list[Model]:
    return [m for m in models if present(m, root) is None]


def fetch(model: Model, root: Path, token: str = "",
          on_progress: Callable | None = None,
          should_stop: Callable[[], bool] | None = None) -> Path:
    return download(model.url, target_for(model, root), expected_bytes=model.bytes,
                    sha256=model.sha256, token=token if "huggingface.co" in model.url else "",
                    on_progress=on_progress, should_stop=should_stop)
