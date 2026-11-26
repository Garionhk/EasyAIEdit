"""The model catalogue and finding files already on disk."""
from __future__ import annotations

from app.workflows.build import (
    KLEIN_CLIP, KLEIN_UNET, KLEIN_VAE, LORAS, QWEN_CLIP, QWEN_UNET, QWEN_VAE, SAM3,
    UNLIMITED_LORA, UNLIMITED_UNET,
)
from setup import models


def test_catalog_names_are_what_the_workflows_ask_for():
    """A file the installer puts somewhere the workflow does not look is no help."""
    names = {m.name for m in models.models_in(list(models.load_catalog()["groups"]))}
    wanted = {QWEN_UNET, QWEN_CLIP, QWEN_VAE, KLEIN_UNET, KLEIN_CLIP, KLEIN_VAE, SAM3,
              UNLIMITED_UNET, UNLIMITED_LORA}
    wanted |= {name for per_engine in LORAS.values() for name in per_engine.values()}
    assert wanted == names


def test_every_entry_has_a_url_and_size():
    for m in models.models_in(list(models.load_catalog()["groups"])):
        assert m.url.startswith("https://") and m.bytes > 0, m.key
        assert m.gated or len(m.sha256) == 64, m.key


def test_present_finds_aliases_and_other_subfolders(tmp_path):
    root = tmp_path / "models"
    (root / "text_encoders" / "QWEN 2.1").mkdir(parents=True)
    (root / "text_encoders" / "QWEN 2.1" / "qwen3vl_8b_int8_convrot.safetensors").write_bytes(b"x")
    (root / "loras" / "QWEN").mkdir(parents=True)
    (root / "loras" / "QWEN" / "qwen-image-2.1-restore.safetensors").write_bytes(b"x")
    qwen = {m.key: m for m in models.models_in(["qwen", "loras"])}
    assert models.present(qwen["qwen_clip"], root)
    assert models.present(qwen["lora_restore_qwen"], root)
    assert not models.present(qwen["qwen_unet"], root)
    missing = {m.key for m in models.missing(list(qwen.values()), root)}
    assert "qwen_clip" not in missing and "qwen_unet" in missing


def test_target_keeps_the_subfolder(tmp_path):
    m = models.models_in(["loras"])[0]
    assert models.target_for(m, tmp_path).parent.name == "EasyAIEdit"
