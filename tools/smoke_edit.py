"""Run one real edit from a terminal, through the same code the window uses.

    python tools/smoke_edit.py edit_spot qwen photo.jpg --set instruction="Make the sky pink"
    python tools/smoke_edit.py outfit_swap qwen person.jpg outfit.jpg --set outfit="red jacket"
    python tools/smoke_edit.py edit_spot klein photo.jpg --mask-text "the cup" --set instruction=...
    python tools/smoke_edit.py restore qwen old.jpg --set megapixels=2 --dump

--dump prints the graph that would be sent and stops.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import edit, preflight            # noqa: E402
from app.comfy.client import ComfyClient   # noqa: E402
from app.config import Config              # noqa: E402
from app.tools import BY_KEY, defaults     # noqa: E402


def _value(text: str):
    for cast in (int, float):
        try:
            return cast(text)
        except ValueError:
            pass
    if text.lower() in ("true", "false"):
        return text.lower() == "true"
    return text


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tool", choices=sorted(BY_KEY))
    ap.add_argument("engine", choices=("qwen", "klein"))
    ap.add_argument("images", nargs="+")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    ap.add_argument("--mask", default="", help="a black-and-white mask PNG")
    ap.add_argument("--mask-text", default="")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--skip-lora", action="append", default=[])
    ap.add_argument("--dump", action="store_true")
    args = ap.parse_args()

    tool = BY_KEY[args.tool]
    values = defaults(tool)
    for item in args.set:
        key, _, text = item.partition("=")
        values[key] = text.split(",") if tool_field_is_multi(tool, key) else _value(text)
    images = {key: str(Path(p).resolve()) for (key, _), p in zip(tool.images, args.images)}
    req = edit.Request(tool=tool, engine=args.engine, images=images, values=values,
                       mask_file=args.mask, mask_text=args.mask_text, seed=args.seed,
                       skip_loras=tuple(args.skip_lora))
    problem = edit.check(req)
    if problem:
        print(problem)
        return 2

    cfg = Config()
    if args.dump:
        fake = {key: Path(p).name for key, p in images.items()}
        fake["mask_in"] = "mask.png"
        print(json.dumps(edit.build(req, cfg.workflow_dir(), fake), indent=2))
        return 0

    client = ComfyClient(cfg.server)
    # The same check the window makes: files found under another name are
    # used, LoRAs this ComfyUI lacks are left out.
    status = preflight.survey(client, cfg.workflow_dir()).get(tool.key, args.engine)
    if not status.runnable:
        print(status.summary())
        return 3
    req.renames = dict(status.renames)
    req.skip_loras = tuple(set(req.skip_loras) | set(status.missing_loras))
    if status.summary():
        print(" ", status.summary())
    out = Path(cfg.get("output_dir"))
    saved = edit.run(client, req, cfg.workflow_dir(), out,
                     on_progress=lambda pct, text: print(f"  {pct:3d}%  {text}"))
    for path in saved:
        print("saved", path)
    return 0


def tool_field_is_multi(tool, key: str) -> bool:
    return any(f.key == key and f.kind == "multi" for f in tool.fields)


if __name__ == "__main__":
    raise SystemExit(main())
