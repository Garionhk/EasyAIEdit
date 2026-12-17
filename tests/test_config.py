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


# --- the ComfyUI version EasyAIEdit is made for -------------------------------

import glob  # noqa: E402
import json  # noqa: E402

from app import COMFYUI_VERSION, version_tuple  # noqa: E402


def test_made_for_comfyui_0_48_2():
    """The ComfyUI EasyAI 1.3.0 installs, shared by every Easy* program."""
    assert COMFYUI_VERSION == "0.48.2"
    assert version_tuple("0.45.0") < version_tuple("0.48.2") < version_tuple("v0.49.1")
    assert version_tuple("") == ()


def test_no_workflow_uses_the_deprecated_textgenerate():
    """0.45.0 marks TextGenerate deprecated in favour of TextGenerateV2."""
    for path in glob.glob("workflows/*/*.json"):
        if path.endswith(".manifest.json"):
            continue
        for node in json.load(open(path, encoding="utf-8")).values():
            assert node["class_type"] != "TextGenerate", path
            if node["class_type"] == "TextGenerateV2":
                assert "images.image1" in node["inputs"] and "image" not in node["inputs"]


def test_old_comfyui_is_named_not_blamed_on_an_add_on():
    from app.preflight import Status, Survey
    assert Survey(comfyui_version="0.43.0").comfyui_outdated
    assert Survey(comfyui_version="0.45.0").comfyui_outdated
    assert "0.48.2" in Survey(comfyui_version="0.45.0").version_note()
    assert not Survey(comfyui_version="0.48.2").comfyui_outdated
    assert not Survey(comfyui_version="").comfyui_outdated        # unknown: say nothing
    text = Status(unknown_nodes=["TextGenerateV2"]).summary()
    assert "ComfyUI 0.48.2 or newer" in text and "add-on" not in text
    assert "ausboss-nodes" in Status(unknown_nodes=["AUSBOSS_NODES_StitchInpaint"]).summary()


def test_setup_reads_the_installed_version(tmp_path):
    from setup.steps import installed_comfyui_version
    (tmp_path / "ComfyUI").mkdir()
    (tmp_path / "ComfyUI" / "comfyui_version.py").write_text(
        '# generated\n__version__ = "0.45.0"\n', encoding="utf-8")
    assert installed_comfyui_version(tmp_path) == "0.45.0"
    assert installed_comfyui_version(tmp_path / "nowhere") == ""


def test_ausboss_is_pinned_to_a_tested_release(monkeypatch, tmp_path):
    """Setup installs AusBoss v2.28.1, not whatever main holds that day."""
    from app.setup import nodes
    pack = nodes.REQUIRED[0]
    assert pack.tag == "v2.28.1"
    asked = []


    def fake_get(url, timeout):
        asked.append(url)
        raise nodes.requests.RequestException("offline")

    monkeypatch.setattr(nodes.requests, "get", fake_get)
    try:
        nodes.Installer(tmp_path)._download_zip(pack, tmp_path / "x")
    except nodes.requests.RequestException:
        pass
    assert asked == ["https://github.com/ausboss/ComfyUI-AusBoss/archive/refs/tags/v2.28.1.zip"]
