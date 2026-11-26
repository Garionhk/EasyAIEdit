"""Outpaint, Cut out + Remove, and Find objects."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image

from app import edit
from app.tools import BY_KEY, CUTOUT, OUTPAINT, defaults, outpaint_pads

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_DIR = ROOT / "workflows"


def _photo(tmp_path, size=(400, 300)) -> str:
    path = tmp_path / "p.png"
    Image.new("RGB", size, "gray").save(path)
    return str(path)


# --- outpaint ----------------------------------------------------------------

def test_pads_reach_the_shape():
    pads = outpaint_pads(400, 300, "16:9", "center")
    width = 400 + pads["left"] + pads["right"]
    assert pads["top"] == pads["bottom"] == 0
    assert abs(width / 300 - 16 / 9) < 0.01
    assert abs(pads["left"] - pads["right"]) <= 1


def test_pads_follow_the_position():
    assert outpaint_pads(400, 300, "16:9", "left")["left"] == 0
    assert outpaint_pads(400, 300, "16:9", "right")["right"] == 0
    tall = outpaint_pads(400, 300, "9:16", "top")
    assert tall["top"] == 0 and tall["bottom"] > 0 and tall["left"] == 0


def test_zoom_out_adds_all_round():
    pads = outpaint_pads(400, 300, "zoom", "center", 0.5)
    assert pads == {"left": 100, "right": 100, "top": 75, "bottom": 75}


def test_same_shape_is_refused(tmp_path):
    photo = _photo(tmp_path, (320, 180))
    values = {**defaults(OUTPAINT), "shape": "16:9"}
    req = edit.Request(tool=OUTPAINT, engine="qwen", images={"image_in": photo},
                       values=values)
    assert "already has that shape" in edit.check(req)


@pytest.mark.parametrize("engine", ["qwen", "klein"])
def test_outpaint_graph_gets_pads_and_instruction(tmp_path, engine):
    photo = _photo(tmp_path)
    values = {**defaults(OUTPAINT), "what": "a red car"}
    req = edit.Request(tool=OUTPAINT, engine=engine, images={"image_in": photo},
                       values=values, seed=3)
    graph = edit.build(req, WORKFLOW_DIR, {"image_in": "p.png"})
    canvas = graph["canvas"]["inputs"]
    assert canvas["image"] == "p.png"
    assert canvas["pad_left"] + canvas["pad_right"] > 0
    prompt = graph["describe"]["inputs"]["prompt"]
    assert prompt.startswith("Write the text-to-image prompt")
    assert prompt.endswith("Also include in the prompt: a red car")
    assert "show" in graph              # the prompt it wrote is kept


# --- cut out + remove --------------------------------------------------------

def test_cutout_prompt_names_the_thing():
    text = CUTOUT.prompt({"what": "the dog", "leave": ""})
    assert text.startswith("Take the dog out of the picture completely")
    assert "Fill the space with the background that would be behind." in text


def test_cutout_by_name_uses_sam_and_saves_two_pictures():
    req = edit.Request(tool=CUTOUT, engine="qwen", images={"image_in": "x.png"},
                       values={**defaults(CUTOUT), "what": "the dog"},
                       mask_text="the dog", seed=1)
    graph = edit.build(req, WORKFLOW_DIR, {"image_in": "x.png"})
    assert graph["sam_text"]["inputs"]["text"] == "the dog"
    assert "mask_file" not in graph and "sized_brush" not in graph
    saves = [n["inputs"]["filename_prefix"] for n in graph.values()
             if n["class_type"] == "SaveImage"]
    assert sorted(saves) == ["EasyAIEdit/cutout_object", "EasyAIEdit/cutout_removed"]


def test_cutout_with_a_painted_mask_skips_sam():
    req = edit.Request(tool=CUTOUT, engine="qwen", images={"image_in": "x.png"},
                       values={**defaults(CUTOUT), "what": "the dog"},
                       mask_file="m.png", seed=1)
    graph = edit.build(req, WORKFLOW_DIR, {"image_in": "x.png", "mask_in": "m.png"})
    assert "sam3" not in graph and "detect" not in graph
    assert graph["edge"]["inputs"]["mask"] == ["sized_brush", 1]


def test_cutout_needs_a_mask():
    req = edit.Request(tool=CUTOUT, engine="qwen", images={"image_in": "x.png"},
                       values={**defaults(CUTOUT), "what": "the dog"})
    assert edit.check(req)
    req.mask_text = "the dog"
    assert edit.check(req) == ""


def test_output_labels():
    assert edit.output_label("cutout_removed_00012_.png", "cutout") == "removed"
    assert edit.output_label("cutout_object_00012_.png", "cutout") == "object"
    assert edit.output_label("restore_00001_.png", "restore") == ""


# --- find objects ------------------------------------------------------------

def test_parse_list_cleans_the_answer():
    text = "Here are the objects:\n1. the man on the left\n- The red mug.\n* the sky\nthe Sky"
    assert edit.parse_list(text) == ["the man on the left", "The red mug", "the sky"]


def test_find_objects_graph_asks_the_question():
    from app.workflows import graph as wf
    for engine in ("qwen", "klein"):
        workflow = wf.load(WORKFLOW_DIR / "find_objects" / f"{engine}.json")
        graph, _ = wf.apply(workflow, {"image_in": "x.png", "prompt": edit.FIND_PROMPT})
        assert graph["list"]["inputs"]["prompt"] == edit.FIND_PROMPT
        assert graph["show"]["class_type"] == "PreviewAny"


@pytest.fixture(scope="module")
def qt_app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "SIBLING_SETTINGS", tmp_path / "none.json")
    c = config.Config(tmp_path / "settings.json")
    c.set("output_dir", str(tmp_path / "out"))
    return c


def test_find_objects_fills_the_list_and_a_click_names_it(qt_app, cfg, tmp_path):
    from app.ui.tool_page import ToolPage
    page = ToolPage(BY_KEY["edit_spot"], cfg)
    page.set_image("image_in", _photo(tmp_path))
    page.name_mode.setChecked(True)
    page.helper = lambda work, done, failed: done(["the cup", "the table"])
    page._find_objects()
    assert page.found.count() == 2
    page._pick_name(page.found.item(1).text())
    assert page.request().mask_text == "the table"


def test_cutout_page_names_from_its_own_field(qt_app, cfg, tmp_path):
    from app.ui.tool_page import ToolPage
    page = ToolPage(CUTOUT, cfg)
    assert page.name_mode.isChecked()            # starts on Name it
    assert not page.mask_name.isVisibleTo(page)
    page.set_image("image_in", _photo(tmp_path))
    page._pick_name("the vase")
    req = page.request()
    assert req.values["what"] == "the vase" and req.mask_text == "the vase"


def test_show_mask_loads_it_for_the_brush(qt_app, cfg, tmp_path):
    from app.ui.tool_page import ToolPage
    page = ToolPage(BY_KEY["edit_spot"], cfg)
    photo = _photo(tmp_path, (200, 100))
    page.set_image("image_in", photo)
    page.name_mode.setChecked(True)
    page.mask_name.setText("the cup")
    mask = tmp_path / "sam.png"
    m = Image.new("L", (200, 100), 0)
    m.paste(255, (10, 10, 60, 60))
    m.save(mask)
    page.helper = lambda work, done, failed: done(mask)
    page._show_mask()
    assert page.paint_mode.isChecked() and page.canvas.has_paint()
    assert page.request().mask_file


def test_queue_refuses_a_partly_invalid_prompt(monkeypatch):
    from app.comfy.client import ComfyClient, PromptRejected

    class Reply:
        status_code = 200

        def json(self):
            return {"prompt_id": "abc", "node_errors": {
                "lora": {"errors": [{"message": "Value not in list"}], "class_type": "X"}}}

    client = ComfyClient()
    monkeypatch.setattr(client.session, "post", lambda *a, **k: Reply())
    with pytest.raises(PromptRejected):
        client.queue({"a": {}})


# --- remove watermark --------------------------------------------------------

from app.tools import WATERMARK  # noqa: E402


def test_watermark_unpainted_mask_is_empty(tmp_path):
    photo = _photo(tmp_path, (64, 48))
    mask = edit.white_mask(photo, tmp_path, empty=True)
    with Image.open(mask) as im:
        assert im.size == (64, 48) and im.getextrema() == (0, 0)


def test_watermark_graph_follows_the_answers():
    values = {**defaults(WATERMARK), "sensitivity": 0.08, "detail": True,
              "also": "the date stamp"}
    req = edit.Request(tool=WATERMARK, engine="qwen", images={"image_in": "x.png"},
                       values=values, seed=9)
    graph = edit.build(req, WORKFLOW_DIR, {"image_in": "x.png", "mask_in": "m.png"})
    assert graph["sensitivity"]["inputs"]["value"] == 0.08
    assert graph["encode"]["inputs"]["resolution"] == 1536
    assert graph["sampler"]["inputs"]["steps"] == 12
    assert "Also remove the date stamp." in graph["encode"]["inputs"]["prompt"]
    # Automatic plus painted, and no LoRA anywhere: a LoRA that shifts the
    # picture would break the paste-back.
    assert graph["mask_image"]["inputs"]["mask"] == ["auto_and_painted", 0]
    assert not any(n["class_type"].startswith("Lora") for n in graph.values())


def test_watermark_only_painted_needs_paint():
    values = {**defaults(WATERMARK), "only_painted": True}
    req = edit.Request(tool=WATERMARK, engine="qwen", images={"image_in": "x.png"},
                       values=values)
    assert "paint over the watermark" in edit.check(req)
    req.mask_file = "m.png"
    assert edit.check(req) == ""
    graph = edit.build(req, WORKFLOW_DIR, {"image_in": "x.png", "mask_in": "m.png"})
    assert graph["mask_image"]["inputs"]["mask"] == ["painted_grown", 0]
    assert "sensitivity" not in graph


def test_watermark_page_has_no_name_option(qt_app, cfg):
    from app.ui.tool_page import ToolPage
    page = ToolPage(WATERMARK, cfg)
    assert not page.name_mode.isVisibleTo(page)
    assert "added to what is found automatically" in page.mask_hint.text()


# --- Qwen-Image-2.1-Unlimited -------------------------------------------------

from app.tools import UNLIMITED  # noqa: E402
from app.workflows.build import UNLIMITED_LORA, UNLIMITED_UNET  # noqa: E402


def _unlimited(images: dict, **values) -> edit.Request:
    return edit.Request(tool=UNLIMITED, engine="qwen", images=images,
                        values={**defaults(UNLIMITED), "prompt": "a lighthouse", **values},
                        seed=4)


@pytest.mark.parametrize("count", [0, 1, 3])
def test_unlimited_keeps_only_the_pictures_given(count):
    keys = ["image_in"] + [f"image_in_{i}" for i in range(2, 11)]
    given = {k: f"{k}.png" for k in keys[:count]}
    req = _unlimited({k: "" for k in keys} | given)
    assert edit.check(req) == ""
    graph = edit.build(req, WORKFLOW_DIR, given)
    loaders = [n for n in graph.values() if n["class_type"] == "LoadImage"]
    assert len(loaders) == count
    refs = [k for k in graph["encode"]["inputs"] if k.startswith("images.")]
    assert refs == [f"images.image_{i}" for i in range(1, count + 1)]
    assert graph["unet"]["inputs"]["unet_name"] == UNLIMITED_UNET
    assert graph["lora_omni"]["inputs"]["lora_name"] == UNLIMITED_LORA
    assert graph["sampler"]["inputs"]["steps"] == 25 and graph["sampler"]["inputs"]["cfg"] == 1.0


def test_unlimited_canvas_size_or_picture_one():
    req = _unlimited({"image_in": "a.png"}, shape="16:9", megapixels=1.5)
    graph = edit.build(req, WORKFLOW_DIR, {"image_in": "a.png"})
    width, height = graph["canvas"]["inputs"]["width"], graph["canvas"]["inputs"]["height"]
    assert graph["sampler"]["inputs"]["latent_image"] == ["canvas", 0]
    assert width % 32 == 0 and height % 32 == 0 and width > height
    req = _unlimited({"image_in": "a.png"}, shape="picture")
    graph = edit.build(req, WORKFLOW_DIR, {"image_in": "a.png"})
    assert "canvas" not in graph
    assert graph["sampler"]["inputs"]["latent_image"] == ["encode", 2]


def test_unlimited_checks():
    assert "prompt" in edit.check(_unlimited({}, prompt="")).lower()
    assert "picture 1" in edit.check(_unlimited({}, shape="picture"))


def test_unlimited_omni_off_and_negative():
    req = _unlimited({}, omni=False, negative="no text")
    graph = edit.build(req, WORKFLOW_DIR, {})
    assert "lora_omni" not in graph
    assert graph["cache"]["inputs"]["model"] == ["unet", 0]
    assert graph["encode"]["inputs"]["negative_prompt"] == "no text"


def test_unlimited_slots_appear_one_at_a_time(qt_app, cfg, tmp_path):
    from app.ui.tool_page import ToolPage
    page = ToolPage(UNLIMITED, cfg)
    zones = list(page._zones.values())
    visible = lambda: [z.isVisibleTo(page) for z in zones]   # noqa: E731
    assert visible()[:3] == [True, False, False]
    zones[0].set_path(_photo(tmp_path))
    assert visible()[:3] == [True, True, False]
    assert zones[1].title.text() == "Picture 2"
