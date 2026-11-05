"""Prompts, sizes and the checks before a run."""
from __future__ import annotations

from app import edit
from app.tools import (
    BY_KEY, CHANGE_WORDS, CHARACTER_SHEET, OUTFIT_SWAP, RESTORE, defaults, sheet_size,
)


def _req(tool, **values) -> edit.Request:
    v = defaults(tool)
    v.update(values)
    return edit.Request(tool=tool, engine=tool.engines[0],
                        images={k: "x.png" for k, _ in tool.images}, values=v)


def test_restore_prompts_are_the_lora_sentences():
    assert RESTORE.prompt({"kind": "photo"}).startswith("Restore the photo:")
    assert RESTORE.prompt({"kind": "old"}).startswith("Restore the old photo:")


def test_change_words_quotes_both_texts():
    text = CHANGE_WORDS.prompt({"old_text": "OPEN", "new_text": "CLOSED"})
    assert 'Replace the text "OPEN" with "CLOSED"' in text
    assert CHANGE_WORDS.prompt({"new_text": "SALE"}).startswith('Change the text to "SALE"')


def test_outfit_prompt_follows_the_lora_card():
    text = OUTFIT_SWAP.prompt({"outfit": "red leather jacket"})
    assert text.startswith("Dress the person in image 1 in the red leather jacket shown in image 2.")


def test_sheet_lists_the_chosen_views():
    text = CHARACTER_SHEET.prompt({"views": ["front", "back"], "background": "white"})
    assert "2 full-body views" in text and "front view, back view" in text


def test_sheet_size_is_on_the_32_grid():
    for shape in ("16:9", "21:9", "3:2", "1:1"):
        w, h = sheet_size(shape, 1.8)
        assert w % 32 == 0 and h % 32 == 0
        assert 1.5e6 < w * h < 2.2e6
    w, h = sheet_size("16:9", 1.8)
    assert w > h


def test_check_wants_every_picture_and_required_answer():
    req = _req(BY_KEY["edit_spot"])
    assert "What should change" not in edit.check(req)
    assert edit.check(req)            # no instruction
    req.values["instruction"] = "make it blue"
    assert edit.check(req) == ""
    req.images["image_in"] = ""
    assert edit.check(req)


def test_values_carry_mask_mode_and_skipped_loras():
    req = _req(BY_KEY["person_swap"], who="the man")
    req.skip_loras = ("consistency",)
    values = edit.values_for(req, {"image_in": "a.png"})
    assert values["mask_by_name"] is False
    assert values["use_consistency"] is False
    req.mask_text = "the man on the left"
    values = edit.values_for(req, {})
    assert values["mask_by_name"] is True and values["mask_text"] == "the man on the left"


def test_restore_has_no_mask_switch():
    values = edit.values_for(_req(RESTORE), {})
    assert "mask_by_name" not in values
    assert values["steps"] == 8


def test_white_mask_matches_the_picture(tmp_path):
    from PIL import Image
    photo = tmp_path / "p.png"
    Image.new("RGB", (123, 77), "red").save(photo)
    mask = edit.white_mask(photo, tmp_path)
    with Image.open(mask) as im:
        assert im.size == (123, 77) and im.getextrema() == (255, 255)


def test_restore_without_the_turbo_file_uses_full_steps():
    req = _req(RESTORE, turbo=True)
    req.skip_loras = ("turbo", "restore")
    values = edit.values_for(req, {})
    assert values["use_turbo"] is False and values["steps"] == 25


def test_jfif_and_tiff_are_uploaded_as_formats_comfyui_loads(tmp_path):
    from PIL import Image
    jfif = tmp_path / "photo.jfif"
    Image.new("RGB", (40, 30), "blue").save(jfif, "JPEG")
    sent = edit.uploadable(jfif)
    assert sent.suffix == ".jpg" and sent.read_bytes() == jfif.read_bytes()
    tif = tmp_path / "scan.tif"
    Image.new("RGB", (40, 30), "red").save(tif)
    sent = edit.uploadable(tif)
    assert sent.suffix == ".png"
    with Image.open(sent) as im:
        assert im.size == (40, 30)
    png = tmp_path / "a.png"
    Image.new("RGB", (4, 4)).save(png)
    assert edit.uploadable(png) == png
