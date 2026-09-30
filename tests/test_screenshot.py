import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox

from codex_rate_manager.ui import MainWindow
from codex_rate_manager import screenshot_service


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    widget = MainWindow(mock=True)
    widget.show()
    QTest.qWait(50)
    yield widget
    app.clipboard().clear()
    widget.exiting = True
    widget.close()
    widget.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("skin", ["neon_future", "graphite", "minimal_dark"])
def test_copy_image_png_dimensions_and_toolbar(window, skin, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    window.skins.apply(skin)
    dialog = QDialog(window)
    QLabel("secret sentinel", dialog)
    dialog.show()
    QTest.qWait(50)
    expected = window.grab().toImage()
    window.screenshot_button.click()
    QTest.qWait(300)
    mime = QApplication.clipboard().mimeData()
    actual = QImage.fromData(mime.data("image/png"), "PNG")
    assert mime.hasImage()
    assert actual.size() == expected.size()
    assert actual == expected
    assert actual.width() == round(window.width() * window.devicePixelRatioF())
    assert window.screenshot_message.text() == "画面をクリップボードへコピーしました"
    assert window.toolbar.width() >= window.toolbar.minimumSizeHint().width()
    window.screenshot._finish()
    assert not window.screenshot_message.text()
    dialog.close()


@pytest.mark.parametrize("state", ["hidden", "minimized"])
def test_temporary_show_and_restore(window, state, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    if state == "hidden":
        window.hide()
    else:
        window.showMinimized()
    window.screenshot.request()
    assert window.isVisible() and not window.isMinimized()
    window.screenshot.request()
    QTest.qWait(2200)
    assert not window.screenshot.busy
    assert not window.screenshot_message.text()
    assert (not window.isVisible()) if state == "hidden" else window.isMinimized()


def test_failure_preserves_clipboard_and_reports_safe_details(window, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    QApplication.clipboard().setText("previous clipboard")
    errors = []
    window.screenshot.failed.connect(errors.append)
    def fail(widget):
        raise RuntimeError("secret token must not enter logs")
    monkeypatch.setattr(screenshot_service, "capture_widget", fail)
    window.screenshot.request()
    QTest.qWait(300)
    assert QApplication.clipboard().text() == "previous clipboard"
    assert window.screenshot_message.text() == "画面のコピーに失敗しました"
    assert "RuntimeError" in errors[0] and "secret" not in errors[0]


def test_keyboard_shortcut(window, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    window.activateWindow()
    QTest.qWait(50)
    QTest.keyClick(window, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    QTest.qWait(300)
    assert window.screenshot_message.text() == "画面をクリップボードへコピーしました"


def test_cancel_keeps_clipboard(window, monkeypatch):
    QApplication.clipboard().setText("original")
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Cancel)
    window.screenshot.request()
    assert not window.screenshot.busy
    assert QApplication.clipboard().text() == "original"


@pytest.mark.parametrize("mode", ["standard", "bar", "mini"])
@pytest.mark.parametrize("skin", ["neon_future", "graphite", "minimal_dark"])
def test_history_composite_without_open_dialog(window, monkeypatch, mode, skin):
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    window.skins.apply(skin)
    window.set_display_mode(mode)
    QTest.qWait(50)
    requests = []
    window.screenshot.history_requested.connect(requests.append)
    window.screenshot.request()
    QTest.qWait(300)
    assert requests == ["7d"]
    main = window.screenshot.main_pixmap
    window.screenshot.history_ready({"rates": [
        {"timestamp": 1000000000, "five_remaining": 74, "weekly_remaining": 32},
        {"timestamp": 1000003600, "five_remaining": 60, "weekly_remaining": 28},
    ], "recoveries": []})
    mime = QApplication.clipboard().mimeData()
    image = QImage.fromData(mime.data("image/png"), "PNG")
    assert mime.hasImage() and image.width() >= main.width()
    assert image.height() > main.height() + 400 * main.devicePixelRatio()
    assert window.screenshot_message.text() == "画面とレート履歴をクリップボードへコピーしました"


def test_history_empty_offers_main_only(window, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    window.screenshot.request()
    QTest.qWait(300)
    window.screenshot.history_ready({"rates": [], "recoveries": []})
    image = QImage.fromData(QApplication.clipboard().mimeData().data("image/png"), "PNG")
    assert image.size() == window.screenshot.main_pixmap.toImage().size()


def test_history_render_failure_offers_main_only(window, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    def fail(*args):
        raise RuntimeError("private data")
    monkeypatch.setattr(screenshot_service, "render_rate_history", fail)
    window.screenshot.request()
    QTest.qWait(300)
    window.screenshot.history_ready({"rates": [{"five_remaining": 42}], "recoveries": []})
    image = QImage.fromData(QApplication.clipboard().mimeData().data("image/png"), "PNG")
    assert image.size() == window.screenshot.main_pixmap.toImage().size()


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.5])
def test_composite_physical_dimensions(window, dpr):
    main = QPixmap(round(240 * dpr), round(120 * dpr))
    main.setDevicePixelRatio(dpr)
    main.fill(Qt.GlobalColor.red)
    graph = QPixmap(round(520 * dpr), round(440 * dpr))
    graph.setDevicePixelRatio(dpr)
    graph.fill(Qt.GlobalColor.blue)
    result = screenshot_service.compose_main_and_history(main, graph, window.skins, {"rates": []})
    assert result.width() == graph.width()
    assert result.height() == main.height() + round(16 * dpr) + round(58 * dpr) + graph.height()
    assert result.toImage().pixelColor(0, 0) == Qt.GlobalColor.red
    assert result.toImage().pixelColor(0, result.height() - 1) == Qt.GlobalColor.blue
