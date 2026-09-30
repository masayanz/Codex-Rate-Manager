"""メイン画面と履歴グラフの画像取得、合成、クリップボードへのコピー。"""

from PySide6.QtCore import QBuffer, QIODevice, QMimeData, QObject, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMessageBox

from .history_charts import HistoryChart


def capture_widget(widget):
    pixmap = widget.grab()
    if pixmap.isNull():
        raise RuntimeError("Empty widget capture")
    return pixmap


def copy_to_clipboard(pixmap):
    if pixmap.isNull():
        raise RuntimeError("Empty clipboard image")
    buffer = QBuffer()
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not pixmap.save(buffer, "PNG"):
        raise RuntimeError("PNG encoding failed")
    mime = QMimeData()
    mime.setData("image/png", buffer.data())
    mime.setImageData(pixmap.toImage())
    clipboard = QApplication.clipboard()
    if clipboard is None:
        raise RuntimeError("Clipboard unavailable")
    clipboard.setMimeData(mime)
    if not clipboard.mimeData().hasImage():
        raise RuntimeError("Clipboard image unavailable after copy")


def capture_and_copy(widget):
    pixmap = capture_widget(widget)
    copy_to_clipboard(pixmap)
    return pixmap


def render_rate_history(data, skins, width, dpr):
    """履歴画面と同じ Chart を画面に表示せず描画する。"""
    chart = HistoryChart()
    try:
        chart.resize(max(520, width), 440)
        tokens = skins.tokens
        background = QColor(tokens.color("window_bg"))
        foreground = QColor(tokens.color("text_primary"))
        grid = QColor(tokens.color("border"))
        for widget in (chart, chart.five, chart.weekly):
            palette = widget.palette()
            palette.setColor(palette.ColorRole.Window, background)
            palette.setColor(palette.ColorRole.Text, foreground)
            palette.setColor(palette.ColorRole.WindowText, foreground)
            palette.setColor(palette.ColorRole.Mid, grid)
            widget.setPalette(palette)
        chart.five.color = QColor(tokens.color("accent"))
        chart.weekly.color = QColor(tokens.color("accent_secondary"))
        chart.set_data(data)
        chart.ensurePolished()
        chart.layout().activate()
        return chart.rendered_pixmap(dpr)
    finally:
        chart.deleteLater()


def compose_main_and_history(main_pixmap, graph_pixmap, skins, data):
    """物理ピクセル座標で合成し、異なる DPR の画像もずれなく配置する。"""
    separator = round(16 * main_pixmap.devicePixelRatio())
    heading = round(58 * main_pixmap.devicePixelRatio())
    width = max(main_pixmap.width(), graph_pixmap.width())
    output = QPixmap(width, main_pixmap.height() + separator + heading + graph_pixmap.height())
    output.fill(QColor(skins.tokens.color("window_bg")))
    painter = QPainter(output)
    main_image = main_pixmap.toImage()
    main_image.setDevicePixelRatio(1)
    painter.drawImage(0, 0, main_image)
    painter.fillRect(0, main_pixmap.height() + separator // 2, width, max(1, round(main_pixmap.devicePixelRatio())), QColor(skins.tokens.color("accent")))
    painter.setPen(QColor(skins.tokens.color("text_primary")))
    font = painter.font()
    font.setPixelSize(round(17 * main_pixmap.devicePixelRatio()))
    font.setBold(True)
    painter.setFont(font)
    top = main_pixmap.height() + separator
    margin = round(16 * main_pixmap.devicePixelRatio())
    painter.drawText(margin, top + round(24 * main_pixmap.devicePixelRatio()), "レート履歴 / RATE HISTORY")
    rates = data.get("rates", [])
    def value(key):
        number = next((r[key] for r in reversed(rates) if r.get(key) is not None), None)
        return "—" if number is None else f"{number:g}%"
    font.setPixelSize(round(12 * main_pixmap.devicePixelRatio()))
    font.setBold(False)
    painter.setFont(font)
    painter.drawText(margin, top + round(46 * main_pixmap.devicePixelRatio()), f"5時間: {value('five_remaining')}    週間: {value('weekly_remaining')}")
    graph_image = graph_pixmap.toImage()
    graph_image.setDevicePixelRatio(1)
    painter.drawImage(0, top + heading, graph_image)
    painter.end()
    return output


class ScreenshotController(QObject):
    failed = Signal(str)
    history_requested = Signal(str)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.busy = False
        self.capture_timer = QTimer(self)
        self.capture_timer.setSingleShot(True)
        self.capture_timer.timeout.connect(self._capture)
        self.restore_timer = QTimer(self)
        self.restore_timer.setSingleShot(True)
        self.restore_timer.timeout.connect(self._finish)

    def request(self):
        if self.busy or self.window.exiting:
            return
        choice = QMessageBox.question(
            self.window, "スクリーンショット", "レート履歴グラフも一緒にコピーしますか？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes,
        )
        if choice == QMessageBox.StandardButton.Cancel:
            return
        self.include_history = choice == QMessageBox.StandardButton.Yes
        self.busy = True
        self.was_hidden = not self.window.isVisible()
        self.old_state = self.window.windowState()
        self.was_minimized = self.window.isMinimized()
        self.window.screenshot_message.clear()
        if self.was_hidden or self.was_minimized:
            self.window.showNormal()
        self.capture_timer.start(200)

    def _capture(self):
        if self.window.exiting:
            self.busy = False
            return
        try:
            if self.include_history:
                self.main_pixmap = capture_widget(self.window)
                self.window.screenshot_message.setText("レート履歴を取得しています...")
                period = "7d"
                history = getattr(self.window, "history_dialog", None)
                if history is not None:
                    period = history.period.currentData() or period
                self.history_requested.emit(period)
                return
            capture_and_copy(self.window)
            message = "画面をクリップボードへコピーしました"
        except Exception as exc:
            self._report_failure(exc)
            message = "画面のコピーに失敗しました"
        self.window.screenshot_message.setText(message)
        self.restore_timer.start(1800)

    def history_ready(self, data):
        if not self.busy or not self.include_history:
            return
        if not data or not any(r.get(key) is not None for r in data.get("rates", []) for key in ("five_remaining", "weekly_remaining")):
            reason = "レート履歴データがありません。" if data is not None else "レート履歴の生成に失敗しました。"
            self._offer_main_only(reason)
            return
        try:
            dpr = self.main_pixmap.devicePixelRatio()
            graph = render_rate_history(data, self.window.skins, round(self.main_pixmap.width() / dpr), dpr)
            combined = compose_main_and_history(self.main_pixmap, graph, self.window.skins, data)
            copy_to_clipboard(combined)
        except Exception as exc:
            self._report_failure(exc)
            self._offer_main_only("レート履歴の生成に失敗しました。")
            return
        self.window.screenshot_message.setText("画面とレート履歴をクリップボードへコピーしました")
        self.restore_timer.start(1800)

    def _offer_main_only(self, reason):
        choice = QMessageBox.question(
            self.window, "スクリーンショット", reason + "\nメイン画面だけコピーしますか？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes,
        )
        if choice == QMessageBox.StandardButton.Yes:
            try:
                copy_to_clipboard(self.main_pixmap)
                self.window.screenshot_message.setText("画面をクリップボードへコピーしました")
            except Exception as exc:
                self._report_failure(exc)
                self.window.screenshot_message.setText("画面のコピーに失敗しました")
        else:
            self.window.screenshot_message.clear()
        self.restore_timer.start(1800)

    def _report_failure(self, exc):
        # 例外本文には外部データが含まれ得るので、型と発生箇所だけ記録する。
        import traceback
        frames = traceback.extract_tb(exc.__traceback__)
        detail = " > ".join(f"{frame.name}:{frame.lineno}" for frame in frames)
        self.failed.emit(f"{type(exc).__name__} ({detail})")

    def _finish(self):
        self.window.screenshot_message.clear()
        if not self.window.exiting:
            if self.was_hidden:
                self.window.hide()
                self.window.setWindowState(self.old_state)
            elif self.was_minimized:
                self.window.setWindowState(self.old_state)
        self.busy = False
