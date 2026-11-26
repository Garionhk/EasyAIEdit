"""Checking a workflow against what a ComfyUI has."""
from __future__ import annotations

from pathlib import Path

from app import preflight
from app.comfy.objectinfo import Capabilities
from app.workflows import graph as wf
from app.workflows.build import LORAS, QWEN_UNET, SAM3

ROOT = Path(__file__).resolve().parent.parent


def _caps(loras=(), checkpoints=(), unets=(QWEN_UNET,), drop=()) -> Capabilities:
    workflow = wf.load(ROOT / "workflows" / "edit_spot" / "qwen.json")
    raw = {}
    for node in workflow.graph.values():
        raw.setdefault(node["class_type"], {"input": {"required": {}}})
    raw["LoraLoaderModelOnly"]["input"]["required"]["lora_name"] = [list(loras)]
    raw["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"] = [list(checkpoints)]
    raw["UNETLoader"]["input"]["required"]["unet_name"] = [list(unets)]
    for name in drop:
        raw.pop(name, None)
    return Capabilities(node_types=set(raw), raw=raw, available=True)


def _check(caps):
    return preflight.check(wf.load(ROOT / "workflows" / "edit_spot" / "qwen.json"), caps)


def test_everything_there():
    status = _check(_caps(loras=[LORAS["consistency"]["qwen"], LORAS["turbo"]["qwen"]],
                          checkpoints=[SAM3]))
    assert status.runnable and not status.missing_loras and status.can_mask_by_name
    assert status.summary() == ""


def test_missing_lora_and_sam_still_run():
    status = _check(_caps())
    assert status.runnable
    assert status.missing_loras == ["consistency", "turbo"]
    assert not status.can_mask_by_name


def test_lora_in_another_folder_is_renamed():
    status = _check(_caps(loras=["QWEN\\qwen-image-2.1-consistency.safetensors",
                                 LORAS["turbo"]["qwen"]]))
    assert not status.missing_loras
    assert status.renames[LORAS["consistency"]["qwen"]] == "QWEN\\qwen-image-2.1-consistency.safetensors"


def test_missing_base_model_blocks():
    status = _check(_caps(unets=["other.safetensors"]))
    assert not status.runnable
    assert "qwen_image_2.1_int8_convrot.safetensors" in status.summary()


def test_missing_ausboss_pack_blocks():
    status = _check(_caps(drop=("AUSBOSS_NODES_CropForInpaint",)))
    assert not status.runnable
    assert "ausboss-nodes" in status.summary()
