"""One edit, from the user's answers to a saved picture. No Qt in here.

The window runs this on a worker thread (app/jobs.py) and tools/smoke_edit.py
runs it from a terminal, so the two can never drift apart.
"""
from __future__ import annotations

import random
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PIL import Image

from app import recipe
from app.comfy.client import ComfyClient, ComfyError
from app.tools import NO_MASK, Tool
from app.workflows import graph as wf
from app.workflows.build import STEPS


class EditError(Exception):
    pass


@dataclass
class Request:
    tool: Tool
    engine: str
    #: binding key -> local file, for each picture the tool asks for.
    images: dict[str, str]
    #: The tool's field answers.
    values: dict
    #: A black-and-white PNG painted in the app, or "" for none.
    mask_file: str = ""
    #: When set, SAM 3.1 finds the area by this name instead of the brush.
    mask_text: str = ""
    seed: int | None = None
    #: LoRAs to leave out, because this ComfyUI does not have them.
    skip_loras: tuple[str, ...] = ()
    model_overrides: dict = field(default_factory=dict)
    #: Model files found under another name: workflow value -> ComfyUI's name.
    renames: dict = field(default_factory=dict)

    def resolved_seed(self) -> int:
        if self.seed is None:
            # Within the seed box's range, so the seed reported is the one the
            # box shows and "Same seed every time" really repeats it.
            self.seed = random.randint(1, 2 ** 31 - 1)
        return self.seed


def prompt_for(req: Request) -> str:
    return req.tool.prompt(req.values)


def check(req: Request) -> str:
    """What is missing from the answers, in a sentence; empty when all is well."""
    from app.i18n import t
    for index, (key, label) in enumerate(req.tool.images, start=1):
        if not req.images.get(key) and not req.tool.optional_images:
            return t("Add a picture for {slot}.", slot=t(label, n=index))
    for key, message in req.tool.required:
        if not str(req.values.get(key, "")).strip():
            return t(message)
    if req.tool.mask_required and not req.mask_file and not req.mask_text.strip():
        return t("Paint over the thing first, or switch to Name it.")
    has_mask = bool(req.mask_file or req.mask_text.strip())
    return req.tool.check({**req.values, "_has_mask": has_mask}, req.images)


def white_mask(image_path: str | Path, folder: Path, empty: bool = False) -> Path:
    """A mask the size of the picture: all white ("change the whole thing"),
    or with ``empty`` all black ("nothing painted")."""
    with Image.open(image_path) as im:
        size = im.size
    kind = "empty" if empty else "full"
    target = folder / f"easyaiedit_mask_{kind}_{size[0]}x{size[1]}.png"
    if not target.exists():
        Image.new("L", size, 0 if empty else 255).save(target)
    return target


#: What ComfyUI's image loaders take as they are.
COMFY_FORMATS = {".png", ".jpg", ".jpeg", ".webp"}


def uploadable(path: str | Path) -> Path:
    """The picture in a form ComfyUI loads: as it is, or a converted copy.

    A .jfif or .jpe is an ordinary JPEG with an unusual name, so it is copied
    under a .jpg name unchanged. Anything else (TIFF, BMP) is written out as a
    PNG. Copies go in the temp folder; the original is never touched.
    """
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in COMFY_FORMATS:
        return path
    folder = Path(tempfile.gettempdir()) / "EasyAIEdit"
    folder.mkdir(parents=True, exist_ok=True)
    if suffix in (".jfif", ".jpe"):
        target = folder / f"{path.stem}.jpg"
        target.write_bytes(path.read_bytes())
        return target
    target = folder / f"{path.stem}.png"
    with Image.open(path) as im:
        im.save(target)
    return target


def values_for(req: Request, uploaded: dict[str, str]) -> dict:
    """Everything written into the workflow."""
    values = dict(uploaded)
    values["prompt"] = prompt_for(req)
    values["seed"] = req.resolved_seed()
    if "turbo" in req.values:
        values["use_turbo"] = bool(req.values["turbo"])
    values.update(req.tool.extra(req.values, req.engine, req.images))
    if req.tool.mask != NO_MASK:
        by_name = bool(req.mask_text.strip())
        values["mask_by_name"] = by_name
        if by_name:
            values["mask_text"] = req.mask_text.strip()
    for name in req.skip_loras:
        values[f"use_{name}"] = False
    if "turbo" in req.skip_loras and values.get("use_turbo") is False and "steps" in values:
        # 8 steps is Turbo's count; without the LoRA that is a smeared picture.
        values["steps"] = STEPS[req.engine]
    values["output"] = f"EasyAIEdit/{req.tool.key}"
    return values


def apply_overrides(graph: dict, overrides: dict[str, str]) -> None:
    """Swap in model files the user picked, keyed "class_type/input"."""
    for node in graph.values():
        class_type = node.get("class_type", "")
        for name, value in (node.get("inputs") or {}).items():
            key = f"{class_type}/{name}"
            if key in overrides and isinstance(value, str):
                node["inputs"][name] = overrides[key]


def build(req: Request, workflow_dir: Path, uploaded: dict[str, str]) -> dict:
    path = wf.find(workflow_dir, req.tool.key, req.engine)
    workflow = wf.load(path)
    graph, _report = wf.apply(workflow, values_for(req, uploaded))
    apply_overrides(graph, req.model_overrides)
    if req.renames:
        for node in graph.values():
            for name, value in (node.get("inputs") or {}).items():
                if isinstance(value, str) and value in req.renames:
                    node["inputs"][name] = req.renames[value]
    return graph


def run(
    client: ComfyClient,
    req: Request,
    workflow_dir: Path,
    output_dir: Path,
    on_progress: Callable[[int, str], None] | None = None,
    on_preview: Callable[[bytes], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    timeout: int = 1800,
) -> list[Path]:
    """Upload, queue, follow, save. Returns the saved pictures."""
    def say(pct: int, text: str) -> None:
        if on_progress:
            on_progress(pct, text)

    say(0, "Uploading pictures")
    uploaded: dict[str, str] = {}
    try:
        for key, path in req.images.items():
            if path:
                uploaded[key] = client.upload_file(uploadable(path))
        if req.tool.mask != NO_MASK and not req.mask_text.strip():
            mask = req.mask_file or str(white_mask(
                req.images["image_in"], Path(tempfile.gettempdir()),
                empty=req.tool.unpainted_is_empty))
            uploaded["mask_in"] = client.upload_file(mask)
    except ComfyError as e:
        raise EditError(str(e)) from e

    graph = build(req, workflow_dir, uploaded)
    started = time.time()
    say(2, "Queued")
    prompt_id, client_id = client.queue(graph)
    finished = client.listen(client_id, prompt_id, on_progress=on_progress,
                             on_preview=on_preview, should_stop=should_stop,
                             timeout=timeout)
    if should_stop and should_stop():
        client.interrupt()
        return []
    results = client.wait_for_results(prompt_id, want=("images",), finished=finished,
                                      timeout=timeout, should_stop=should_stop)
    if not results:
        raise EditError("ComfyUI finished without returning a picture.")

    # Text a workflow wrote along the way, such as the prompt Outpaint had
    # the vision model write. Kept in the settings file beside the picture.
    texts = client.collect_text(prompt_id)

    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    saved = []
    for result in sorted(results, key=lambda r: r.filename):
        stem = f"{stamp}_{req.tool.key}"
        label = output_label(result.filename, req.tool.key)
        if label:
            stem += f"_{label}"
        path = client.save_result(result, output_dir, stem=stem)
        recipe.save(path, req, seconds=time.time() - started, text="\n".join(texts))
        saved.append(path)
    say(100, "Done")
    return saved


def output_label(filename: str, tool_key: str) -> str:
    """"cutout_removed_00003_.png" -> "removed": which of a tool's outputs this is.

    Empty for a tool with one output, whose files are saved as just
    "<tool>_00001_.png".
    """
    stem = re.sub(r"_\d+_?$", "", Path(filename).stem)
    if stem.startswith(tool_key + "_"):
        return stem[len(tool_key) + 1:]
    return ""


# --- helpers the mask controls use -------------------------------------------

#: What the vision model is asked when the user presses Find objects.
FIND_PROMPT = (
    "List the separate things in this picture that someone might want to select "
    "and edit: people, animals, objects, pieces of clothing, text, and areas such "
    "as the sky, the floor or the background. Name each one the way you would "
    "point at it, in a few words, with its colour or position when there is more "
    "than one of a kind - for example: the man on the left, the red mug, the sky. "
    "One per line, at most 20 lines, no numbers, no bullets, no other text.")


def parse_list(text: str) -> list[str]:
    """The model's answer, as clean unique names in its order."""
    names, seen = [], set()
    for line in text.replace(",", "\n").splitlines():
        name = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip().strip(".").strip()
        if not name or len(name) > 60 or name.lower().startswith(("here", "list")):
            continue
        if name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return names[:20]


def _run_helper(client: ComfyClient, graph: dict, timeout: int) -> str:
    prompt_id, client_id = client.queue(graph)
    finished = client.listen(client_id, prompt_id, timeout=timeout)
    return prompt_id if finished or client.history(prompt_id) else ""


def find_objects(client: ComfyClient, workflow_dir: Path, engine: str, image: str,
                 timeout: int = 300) -> list[str]:
    """Ask the vision model to name what is in the picture."""
    workflow = wf.load(wf.find(workflow_dir, "find_objects", engine))
    graph, _ = wf.apply(workflow, {"image_in": client.upload_file(uploadable(image)),
                                   "prompt": FIND_PROMPT})
    prompt_id = _run_helper(client, graph, timeout)
    texts = client.wait_for_text(prompt_id, finished=True) if prompt_id else []
    return parse_list("\n".join(texts))


def preview_mask(client: ComfyClient, workflow_dir: Path, image: str, name: str,
                 folder: Path, timeout: int = 300) -> Path:
    """What SAM 3.1 finds for a name, as a black-and-white PNG at the photo's size."""
    workflow = wf.load(wf.find(workflow_dir, "mask_preview", "any"))
    graph, _ = wf.apply(workflow, {"image_in": client.upload_file(uploadable(image)),
                                   "mask_by_name": True, "mask_text": name,
                                   "output": "EasyAIEdit/mask_preview"})
    prompt_id = _run_helper(client, graph, timeout)
    results = (client.wait_for_results(prompt_id, want=("images",), finished=True)
               if prompt_id else [])
    if not results:
        raise EditError(f"SAM 3.1 found nothing called \"{name}\".")
    return client.save_result(results[0], folder, stem="sam_mask")
