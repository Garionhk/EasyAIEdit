"""The shipped workflows, their manifests, and filling them in."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import edit
from app.tools import BY_KEY, TOOLS, defaults
from app.workflows import graph as wf
from app.workflows.build import LORAS, SAM3, WORKFLOWS

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_DIR = ROOT / "workflows"


@pytest.mark.parametrize("key", list(WORKFLOWS), ids=lambda k: f"{k[0]}-{k[1]}")
def test_files_match_the_builder(key):
    """workflows/ is generated; a stale file means build_workflows.py was not run."""
    tool, engine = key
    g = WORKFLOWS[key]()
    on_disk = json.loads((WORKFLOW_DIR / tool / f"{engine}.json").read_text(encoding="utf-8"))
    assert on_disk == json.loads(json.dumps(g.nodes)), \
        "run: python tools/build_workflows.py"


@pytest.mark.parametrize("key", list(WORKFLOWS), ids=lambda k: f"{k[0]}-{k[1]}")
def test_bindings_point_at_real_unwired_inputs(key):
    tool, engine = key
    workflow = wf.load(WORKFLOW_DIR / tool / f"{engine}.json")
    for name, target in workflow.bindings.items():
        for node_id, input_name in wf.binding_targets(target):
            assert node_id in workflow.graph, f"{name} -> missing node {node_id}"
            inputs = workflow.graph[node_id]["inputs"]
            assert input_name in inputs, f"{name} -> {node_id}.{input_name} missing"
            assert not wf.is_link(inputs[input_name]), f"{name} is wired"
    for name, target in workflow.switches.items():
        for node_id in wf.switch_targets(target):
            assert workflow.graph[node_id]["class_type"] == wf.SWITCH, name
    for name in workflow.optional:
        assert name in workflow.bindings, f"optional {name} is not bound"


@pytest.mark.parametrize("key", list(WORKFLOWS), ids=lambda k: f"{k[0]}-{k[1]}")
def test_every_link_points_at_a_node(key):
    tool, engine = key
    graph = wf.load(WORKFLOW_DIR / tool / f"{engine}.json").graph
    for node_id, node in graph.items():
        for name, value in node["inputs"].items():
            if wf.is_link(value):
                assert value[0] in graph, f"{node_id}.{name} -> {value[0]}"


def test_every_tool_has_a_workflow_for_each_engine():
    for tool in TOOLS:
        for engine in tool.engines:
            assert (tool.key, engine) in WORKFLOWS, (tool.key, engine)


def _request(tool_key: str, engine: str, **kw) -> edit.Request:
    tool = BY_KEY[tool_key]
    values = defaults(tool)
    values.update(kw.pop("values", {}))
    images = {key: f"C:/pictures/{key}.png" for key, _ in tool.images}
    return edit.Request(tool=tool, engine=engine, images=images, values=values, seed=5, **kw)


def _uploaded(req: edit.Request) -> dict:
    up = {key: f"{key}.png" for key in req.images}
    up["mask_in"] = "mask.png"
    return up


def test_brush_mask_drops_sam_and_name_branch():
    req = _request("edit_spot", "qwen", values={"instruction": "Make it blue"})
    graph = edit.build(req, WORKFLOW_DIR, _uploaded(req))
    classes = {n["class_type"] for n in graph.values()}
    assert wf.SWITCH not in classes
    assert "AUSBOSS_NODES_MaskByName" not in classes
    assert all(n["inputs"].get("ckpt_name") != SAM3 for n in graph.values())
    assert graph["mask_file"]["inputs"]["image"] == "mask.png"
    assert graph["crop"]["inputs"]["mask"] == ["mask_brush", 0]
    assert graph["sampler"]["inputs"]["seed"] == 5
    assert "Make it blue" in graph["encode"]["inputs"]["prompt"]


def test_name_mask_uses_sam_and_drops_the_file():
    req = _request("edit_spot", "klein", values={"instruction": "x"}, mask_text="the cup")
    graph = edit.build(req, WORKFLOW_DIR, _uploaded(req))
    assert "mask_file" not in graph
    assert graph["mask_name"]["inputs"]["name"] == "the cup"
    assert graph["crop"]["inputs"]["mask"] == ["mask_name", 0]


def test_a_missing_lora_is_left_out():
    req = _request("person_swap", "qwen", skip_loras=("consistency",))
    graph = edit.build(req, WORKFLOW_DIR, _uploaded(req))
    assert "lora_consistency" not in graph
    assert graph["cache"]["inputs"]["model"] == ["unet", 0]


def test_lora_is_used_when_present():
    req = _request("outfit_swap", "qwen", values={"outfit": "red jacket"})
    graph = edit.build(req, WORKFLOW_DIR, _uploaded(req))
    assert graph["lora_outfit"]["inputs"]["lora_name"] == LORAS["outfit"]["qwen"]
    assert graph["encode"]["inputs"]["images.image_2"] == ["ref_2", 0]
    assert graph["ref_2"]["inputs"]["image"] == "image_in_2.png"


def test_restore_turbo_switch_sets_steps():
    on = edit.build(_request("restore", "qwen", values={"turbo": True}), WORKFLOW_DIR,
                    {"image_in": "a.png"})
    off = edit.build(_request("restore", "qwen", values={"turbo": False}), WORKFLOW_DIR,
                     {"image_in": "a.png"})
    # Turbo: the official LoRA and the template's 8-sigma sampler, nothing else.
    assert "lora_turbo" in on and "turbo_sampler" in on and "sampler" not in on
    assert on["decode"]["inputs"]["samples"] == ["turbo_sampler", 0]
    assert len(on["turbo_sigmas"]["inputs"]["sigmas"].split(",")) == 9   # 8 steps
    assert on["turbo_guider"]["inputs"]["cfg"] == 1.0
    assert on["turbo_noise"]["inputs"]["noise_seed"] == 5            # the seed reaches it
    assert off["sampler"]["inputs"]["steps"] == 25
    assert "lora_turbo" not in off and "turbo_sampler" not in off


@pytest.mark.parametrize("tool_key", [t.key for t in TOOLS if "qwen" in t.engines
                                      and t.key != "unlimited"])
def test_every_qwen_tool_has_the_official_turbo(tool_key):
    from app.workflows.build import LORAS
    tool = BY_KEY[tool_key]
    assert any(f.key == "turbo" for f in tool.fields)
    req = _request(tool_key, "qwen", values={"turbo": True, "instruction": "x",
                                             "new_text": "x", "what": "x"},
                   mask_text="x" if tool.mask != "none" else "")
    graph = edit.build(req, WORKFLOW_DIR, _uploaded(req))
    assert graph["lora_turbo"]["inputs"]["lora_name"] == LORAS["turbo"]["qwen"]
    assert "turbo_sampler" in graph and "sampler" not in graph


def test_klein_has_no_turbo():
    req = _request("edit_spot", "klein", values={"turbo": True, "instruction": "x"})
    graph = edit.build(req, WORKFLOW_DIR, _uploaded(req))
    assert "lora_turbo" not in graph and "sampler" in graph


def test_one_switch_flips_several_nodes_and_one_value_reaches_several_inputs():
    workflow = wf.Workflow(path=Path("x.json"), graph={
        "a": {"class_type": "LoadImage", "inputs": {"image": "a"}},
        "b": {"class_type": "LoadImage", "inputs": {"image": "b"}},
        "s1": {"class_type": wf.SWITCH, "inputs": {"switch": False, "on_true": ["a", 0],
                                                   "on_false": ["b", 0]}},
        "s2": {"class_type": wf.SWITCH, "inputs": {"switch": False, "on_true": ["a", 0],
                                                   "on_false": ["b", 0]}},
        "out1": {"class_type": "SaveImage", "inputs": {"images": ["s1", 0]}},
        "out2": {"class_type": "SaveImage", "inputs": {"images": ["s2", 0]}},
    }, bindings={"name": [["a", "image"], ["b", "image"]]}, switches={"go": ["s1", "s2"]})
    graph, _ = wf.apply(workflow, {"go": True, "name": "z.png"})
    assert graph["out1"]["inputs"]["images"] == ["a", 0] == graph["out2"]["inputs"]["images"]
    assert graph["a"]["inputs"]["image"] == "z.png" and "b" not in graph


def test_renamed_model_is_swapped_in():
    req = _request("character_sheet", "qwen",
                   renames={"QWEN 2.1\\qwen_image_2.1_int8_convrot.safetensors": "mine.safetensors"})
    graph = edit.build(req, WORKFLOW_DIR, {"image_in": "a.png"})
    assert graph["unet"]["inputs"]["unet_name"] == "mine.safetensors"


def test_writing_over_a_link_is_refused():
    workflow = wf.Workflow(path=Path("x.json"), graph={
        "a": {"class_type": "LoadImage", "inputs": {"image": "x.png"}},
        "s": {"class_type": "SaveImage", "inputs": {"images": ["a", 0]}},
    }, bindings={"bad": ["s", "images"]}, switches={})
    graph, report = wf.apply(workflow, {"bad": "oops"})
    assert graph["s"]["inputs"]["images"] == ["a", 0]
    assert report.skipped == ["bad"]


def test_prune_keeps_only_what_feeds_an_output():
    graph = {
        "a": {"class_type": "LoadImage", "inputs": {}},
        "b": {"class_type": "LoadImage", "inputs": {}},
        "sw": {"class_type": wf.SWITCH,
               "inputs": {"switch": True, "on_true": ["a", 0], "on_false": ["b", 0]}},
        "s": {"class_type": "SaveImage", "inputs": {"images": ["sw", 0]}},
    }
    wf.resolve_switches(graph)
    wf.prune(graph)
    assert set(graph) == {"a", "s"}
    assert graph["s"]["inputs"]["images"] == ["a", 0]
