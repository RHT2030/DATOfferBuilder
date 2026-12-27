"""Evidence overlays remain independent from the user's image selection."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QColor
from PySide6.QtWidgets import QApplication

from ui_components import ScreenshotView


@pytest.fixture
def screenshot():
    app = QApplication.instance() or QApplication([])
    view = ScreenshotView()
    view.resize(500, 350)
    image = QImage(2000, 1200, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    view.set_image(image)
    view.show()
    app.processEvents()
    yield view
    view.close()


def test_highlighting_reveals_and_enlarges_words_without_touching_crop(screenshot):
    assert screenshot.restore_selection((100, 100, 1000, 800))
    original = screenshot.selection
    selection_item = screenshot.selection_item
    signals = []
    screenshot.selectionChanged.connect(lambda: signals.append(True))
    original_scale = screenshot.transform().m11()
    assert screenshot.show_source_highlight([(1600, 800, 1700, 810)])
    assert screenshot.selection == original
    assert screenshot.selection_item is selection_item
    assert signals == []
    assert screenshot.transform().m11() > original_scale
    rect = screenshot.highlight_items[0].rect()
    assert screenshot.mapToScene(screenshot.viewport().rect()).boundingRect().contains(rect)
    assert screenshot.highlight_items[0].acceptedMouseButtons() == Qt.MouseButton.NoButton
    screenshot.clear_source_highlight()
    assert screenshot.highlight_items == []
    assert screenshot.selection == original


def test_highlight_never_shrinks_a_users_close_zoom(screenshot):
    screenshot.zoom(4 / screenshot.transform().m11())
    close_scale = screenshot.transform().m11()
    assert screenshot.show_source_highlight([(100, 100, 150, 112)])
    assert screenshot.transform().m11() == close_scale


def test_bad_sources_and_new_image_clear_only_the_overlay(screenshot):
    assert screenshot.show_source_highlight([(100, 100, 150, 112)])
    assert not screenshot.show_source_highlight([(float("nan"), 0, 1, 2), (-10, 10, 1, 20), (10, 10, 1, 20)])
    assert screenshot.highlight_items == []
    assert screenshot.show_source_highlight([(100, 100, 150, 112)])
    screenshot.set_image(None)
    assert screenshot.highlight_items == []
    assert not screenshot.show_source_highlight([(100, 100, 150, 112)])


def test_restore_selection_restores_outline_and_rejects_invalid_snapshots(screenshot):
    assert screenshot.restore_selection((100, 100, 300, 250))
    rect = screenshot.selection_item.rect()
    assert (rect.left(), rect.top(), rect.right(), rect.bottom()) == screenshot.selection
    assert not screenshot.restore_selection((100, 100, 101, 101))
    assert screenshot.selection is None and screenshot.selection_item is None
    assert not screenshot.restore_selection((0, 0, float("inf"), 200))
