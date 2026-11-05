"""Settings and the workflows copied out of the exe."""
from __future__ import annotations

from app.config import copy_shipped_workflows


def test_shipped_workflows_are_copied_out(tmp_path):
    shipped = tmp_path / "bundle"
    (shipped / "edit_spot").mkdir(parents=True)
    (shipped / "edit_spot" / "qwen.json").write_text("{}", encoding="utf-8")
    target = tmp_path / "data" / "workflows"
    target.mkdir(parents=True)
    assert copy_shipped_workflows(target, shipped) == 1
    assert (target / "edit_spot" / "qwen.json").read_text(encoding="utf-8") == "{}"
    assert copy_shipped_workflows(target, shipped) == 0        # already current
    (shipped / "edit_spot" / "qwen.json").write_text('{"new": 1}', encoding="utf-8")
    assert copy_shipped_workflows(target, shipped) == 1        # a newer exe wins


def test_same_folder_is_left_alone(tmp_path):
    assert copy_shipped_workflows(tmp_path, tmp_path) == 0
