"""The window and the mask canvas, offscreen."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def qt_app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "SIBLING_SETTINGS", tmp_path / "none.json")
    c = config.Config(tmp_path / "settings.json")
    c.set("output_dir", str(tmp_path / "out"))
    c.set("auto_launch", False)
    return c


def _photo(tmp_path, size=(200, 100)):
    path = tmp_path / "photo.png"
    Image.new("RGB", size, "gray").save(path)
    return str(path)


def _press(widget, x, y, kind):
    event = QMouseEvent(kind, QPointF(x, y), QPointF(x, y), Qt.LeftButton,
                        Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(widget, event)


def test_mask_is_painted_at_photo_size(qt_app, tmp_path):
    from app.ui.mask_canvas import MaskCanvas
    canvas = MaskCanvas()
    canvas.resize(400, 400)
    canvas.set_photo(_photo(tmp_path))
    assert not canvas.has_paint()
    from PySide6.QtCore import QEvent
    _press(canvas, 200, 200, QEvent.MouseButtonPress)
    _press(canvas, 260, 200, QEvent.MouseButtonRelease)
    assert canvas.has_paint()
    saved = canvas.save_mask(tmp_path / "m.png")
    with Image.open(saved) as im:
        assert im.size == (200, 100)
        assert im.convert("L").getextrema() == (0, 255)
    canvas.invert()
    assert canvas.has_paint()
    canvas.clear()
    assert not canvas.has_paint()


def test_window_builds_a_page_per_tool(qt_app, cfg):
    from app.tools import TOOLS
    from app.ui.main_window import MainWindow
    window = MainWindow(cfg)
    assert window.nav.count() == len(TOOLS)
    assert set(window.pages) == {t.key for t in TOOLS}
    for page in window.pages.values():
        assert not page.run_button.isEnabled()      # no engine yet
    window.close()


def test_page_round_trips_a_recipe(qt_app, cfg, tmp_path):
    from app.tools import BY_KEY
    from app.ui.tool_page import ToolPage
    page = ToolPage(BY_KEY["character_sheet"], cfg)
    photo = _photo(tmp_path)
    page.load_recipe({"engine": "klein", "values": {"views": ["front", "side"],
                                                    "shape": "21:9", "megapixels": 2.0},
                      "images": {"image_in": photo}, "seed": 1234})
    req = page.request()
    assert req.engine == "klein"
    assert req.values["views"] == ["front", "side"]
    assert req.values["shape"] == "21:9"
    assert req.images["image_in"] == photo
    assert req.seed == 1234


def test_name_mode_sends_text_not_a_file(qt_app, cfg, tmp_path):
    from app.tools import BY_KEY
    from app.ui.tool_page import ToolPage
    page = ToolPage(BY_KEY["edit_spot"], cfg)
    page.set_image("image_in", _photo(tmp_path))
    page.name_mode.setChecked(True)
    page.mask_name.setText("the sky")
    req = page.request()
    assert req.mask_text == "the sky" and req.mask_file == ""
