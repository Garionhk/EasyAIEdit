"""Write every workflow in app/workflows/build.py to workflows/.

    python tools/build_workflows.py

Run after changing build.py. Files are overwritten: the code is the source,
and a hand edit to a generated file belongs in build.py instead.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.workflows.build import WORKFLOWS        # noqa: E402
from app.workflows.graph import MANIFEST_SUFFIX  # noqa: E402


def main() -> int:
    out = ROOT / "workflows"
    for (tool, engine), make in WORKFLOWS.items():
        g = make()
        folder = out / tool
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{engine}.json").write_text(
            json.dumps(g.nodes, indent=2, ensure_ascii=False), encoding="utf-8")
        (folder / f"{engine}{MANIFEST_SUFFIX}").write_text(
            json.dumps(g.manifest(tool, engine), indent=2, ensure_ascii=False),
            encoding="utf-8")
        print(f"{tool}/{engine}: {len(g.nodes)} nodes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
