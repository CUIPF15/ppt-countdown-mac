"""macOS 悬浮透明倒计时主卡片、双屏演讲者白色卡片与场控提词横幅模块。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QScreen,
)
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config import AppConfig, save_config
from ppt_monitor_mac import configure_macos_floating_window, is_presentation_playing
from remote_server import RemoteServer
from settings_dialog import SettingsDialog


class CustomDurationDialog(QDialog):
    """快速输入自定义倒计时时长的弹窗。"""

    def __init__(self, current_seconds: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("自定义倒计时时间")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.min_spin = QSpinBox()
        self.min_spin.setRange(0, 999)
        self.min_spin.setValue(current_seconds // 60)
        self.min_spin.setSuffix(" 分钟")

        self.sec_spin = QSpinBox()
        self.sec_spin.setRange(0, 59)
        self.sec_spin.setValue(current_seconds % 60)
        self.sec_spin.setSuffix(" 秒")

        form.addRow("分钟：", self.min_spin)
        form.addRow("秒数：", self.sec_spin)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("确定")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_total_seconds(self) -> int:
        return max(1, self.min_spin.value() * 60 + self.sec_spin.value())


class CountdownTextWidget(QWidget):
    """矢量抗锯齿倒计时文字绘制画布（支持描边与完全透明背景）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = "05:00"
        self._font = QFont("PingFang SC", 64, QFont.Bold)
        self._text_color = QColor("#FFFFFF")
        self._enable_stroke = True
        self._stroke_color = QColor("#000000")
        self._stroke_width = 2.5
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def update_style(
        self,
        text: str,
        font_family: str,
        font_size: int,
        font_bold: bool,
        text_color: str,
        enable_stroke: bool,
        stroke_color: str,
        stroke_width: float,
    ) -> None:
        self._text = text
        self._font = QFont(font_family, font_size)
        self._font.setBold(font_bold)
        self._text_color = QColor(text_color)
        self._enable_stroke = enable_stroke
        self._stroke_color = QColor(stroke_color)
        self._stroke_width = stroke_width
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        fm = QFontMetricsF(self._font)
        sample = "-00:00" if len(self._text) <= 6 else "-00:00:00"
        width = max(fm.horizontalAdvance(self._text), fm.horizontalAdvance(sample))
        height = fm.ascent() + fm.descent()
        pad = int(self._stroke_width * 2 + 16)
        return QSize(int(width) + pad * 2, int(height) + pad)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        fm = QFontMetricsF(self._font)
        text_width = fm.horizontalAdvance(self._text)
        x = (self.width() - text_width) / 2.0
        y = (self.height() + fm.ascent() - fm.descent()) / 2.0

        path = QPainterPath()
        path.addText(x, y, self._font, self._text)

        if self._enable_stroke and self._stroke_width > 0:
            pen = QPen(
                self._stroke_color,
                self._stroke_width * 2,
                Qt.SolidLine,
                Qt.RoundCap,
                Qt.RoundJoin,
            )
            painter.strokePath(path, pen)
        painter.fillPath(path, self._text_color)


class PrompterBannerWidget(QWidget):
    """演讲者场控提词悬浮横幅（双屏仅在演讲者屏显示，鼠标穿透，新消息闪烁 2 下）。"""

    def __init__(self) -> None:
        super().__init__()
        self._message = ""
        self._flash_ticks = 0

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        self._flash_timer = QTimer(self)
        self._flash_timer.setInterval(220)
        self._flash_timer.timeout.connect(self._on_flash)

    @property
    def current_message(self) -> str:
        return self._message

    def _on_flash(self) -> None:
        if self._flash_ticks > 0:
            self._flash_ticks -= 1
            self.update()
        else:
            self._flash_timer.stop()

    def show_message(self, text: str, anchor: QRect, screen: QScreen | None) -> None:
        self._message = (text or "").strip()
        if not self._message:
            self.hide_message()
            return

        scr = screen or QGuiApplication.primaryScreen()
        geo = scr.geometry()
        max_w = min(640, max(280, geo.width() - 60))

        font = QFont("PingFang SC", 20, QFont.Bold)
        fm = QFontMetricsF(font)
        rect = fm.boundingRect(QRectF(0, 0, max_w - 40, 400), Qt.TextWordWrap | Qt.AlignCenter, self._message)
        w = min(max_w, max(200, int(rect.width()) + 44))
        h = max(56, int(rect.height()) + 26)
        self.resize(w, h)

        x = anchor.left() + (anchor.width() - w) // 2
        y = anchor.bottom() + 10
        if y + h > geo.bottom() - 12:
            y = anchor.top() - h - 10
        x = max(geo.left() + 12, min(x, geo.right() - w - 12))
        self.move(x, y)

        self._flash_ticks = 4
        self.show()
        configure_macos_floating_window(self, click_through=True)
        self.update()
        self._flash_timer.start()

    def hide_message(self) -> None:
        self._message = ""
        self._flash_ticks = 0
        self._flash_timer.stop()
        if self.isVisible():
            self.hide()

    def paintEvent(self, _event) -> None:
        if not self._message:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        highlight = (self._flash_ticks % 2) == 1
        bg = QColor(180, 83, 9, 235) if highlight else QColor(15, 23, 42, 215)
        border = QColor(254, 240, 138, 255) if highlight else QColor(245, 158, 11, 230)
        fg = QColor("#FFFFFF") if highlight else QColor("#FEF08A")

        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        painter.setBrush(bg)
        painter.setPen(QPen(border, 2))
        painter.drawRoundedRect(r, 14, 14)

        painter.setPen(fg)
        painter.setFont(QFont("PingFang SC", 20, QFont.Bold))
        painter.drawText(self.rect().adjusted(18, 10, -18, -10), Qt.AlignCenter | Qt.TextWordWrap, self._message)


class PresenterMirrorCard(QWidget):
    """双屏扩展模式下显示在演讲者视图屏的同步卡片（正常纯白，预警/超时同步变色）。"""

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self._dragging = False
        self._drag_offset = QPoint()
        self._hovered = False
        self._last_layout_key: tuple | None = None

        self.setWindowTitle("演讲者视图倒计时")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        self.canvas = CountdownTextWidget(self)
        layout.addWidget(self.canvas, 1, Qt.AlignCenter)

    def sync_display(self, time_str: str, text_color: str, config: AppConfig) -> None:
        self.config = config
        self.canvas.update_style(
            text=time_str,
            font_family=config.font_family,
            font_size=config.font_size,
            font_bold=config.font_bold,
            text_color=text_color,
            enable_stroke=config.enable_stroke,
            stroke_color="#000000",
            stroke_width=config.stroke_width,
        )
        self.setCursor(Qt.ArrowCursor if config.is_locked else Qt.OpenHandCursor)
        layout_key = (
            config.font_family,
            config.font_size,
            config.font_bold,
            config.enable_stroke,
            config.stroke_width,
            len(time_str) > 6,
        )
        if layout_key != self._last_layout_key:
            self._last_layout_key = layout_key
            self.adjustSize()
        self.update()

    def place_on_screen(self, target_screen: QScreen) -> None:
        geo = target_screen.geometry()
        card_w = max(self.width(), self.sizeHint().width())
        px, py = self.config.presenter_pos_x, self.config.presenter_pos_y
        if px is not None and py is not None and geo.contains(QPoint(px + 20, py + 20)):
            self.move(px, py)
        else:
            margin = 36
            self.move(max(geo.x() + margin, geo.x() + geo.width() - card_w - margin), geo.y() + margin)

    def ensure_floating(self) -> None:
        if self.isVisible():
            configure_macos_floating_window(
                self,
                click_through=self.config.is_locked and self.config.click_through_when_locked,
            )

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        if self._hovered:
            painter.setBrush(QColor(20, 22, 30, 50))
            painter.setPen(QPen(QColor(255, 255, 255, 75), 1))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 14, 14)
        else:
            painter.setBrush(QColor(0, 0, 0, 1))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(QRectF(self.canvas.geometry()).adjusted(-6, -4, 6, 4), 12, 12)

    def enterEvent(self, event: QEvent) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        if not self._dragging:
            self._hovered = False
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and not self.config.is_locked:
            self._dragging = True
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging and not self.config.is_locked:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.OpenHandCursor if not self.config.is_locked else Qt.ArrowCursor)
            self.config.presenter_pos_x = self.x()
            self.config.presenter_pos_y = self.y()
            save_config(self.config)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class CountdownCardWindow(QWidget):
    """macOS 透明悬浮倒计时主窗口（含双屏同步、延迟计时、手机遥控与提词）。"""

    quit_requested = Signal()
    remote_action_received = Signal(str, str)

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self.remaining_seconds = 0 if self._is_countup() else config.duration_seconds
        self.pending_delay_seconds = 0
        self._delay_triggered_by_ppt = False
        self.is_running = False
        self._ppt_was_playing = False
        self._dragging = False
        self._drag_offset = QPoint()
        self._hovered = False
        self._menu_open = False
        self._settings_dialog: SettingsDialog | None = None
        self._last_layout_key: tuple | None = None
        self._saved_pos_before_follow: tuple[int, int] | None = None

        self.presenter_card = PresenterMirrorCard(config)
        self.prompter_banner = PrompterBannerWidget()
        self.remote_server = RemoteServer(self._build_remote_state, self._emit_remote_action)
        self.remote_action_received.connect(self._execute_remote_action)

        self._leave_timer = QTimer(self)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.setInterval(80)
        self._leave_timer.timeout.connect(self._confirm_leave)

        self._prompter_hide_timer = QTimer(self)
        self._prompter_hide_timer.setSingleShot(True)
        self._prompter_hide_timer.timeout.connect(self.prompter_banner.hide_message)

        self._setup_window_flags()
        self._init_ui()
        self._setup_timers()
        self.apply_config(self.config, reset_timer=True)
        self.move(self.config.pos_x, self.config.pos_y)
        self._sync_remote_server()

    def _is_countup(self) -> bool:
        return self.config.timer_mode == "countup"

    def _setup_window_flags(self) -> None:
        self.setWindowTitle("PPT 倒计时小卡片")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)

    def _init_ui(self) -> None:
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(14, 10, 14, 10)
        self.main_layout.setSpacing(6)

        self.control_bar = QWidget(self)
        self.control_bar.setObjectName("controlBar")
        self.control_bar.setStyleSheet(
            """
            QWidget#controlBar {
                background-color: rgba(20, 22, 30, 200);
                border: 1px solid rgba(255, 255, 255, 45);
                border-radius: 14px;
            }
            QPushButton {
                background: transparent; color: #F3F4F6; border: none;
                border-radius: 8px; padding: 3px 7px; font-size: 12px;
            }
            QPushButton:hover { background-color: rgba(255, 255, 255, 38); }
            QPushButton[locked="true"] {
                background-color: rgba(245, 158, 11, 195); color: #111827; font-weight: bold;
            }
            """
        )

        bar_layout = QHBoxLayout(self.control_bar)
        bar_layout.setContentsMargins(8, 3, 8, 3)
        bar_layout.setSpacing(4)

        self.btn_play = QPushButton("▶")
        self.btn_play.clicked.connect(self.toggle_running)
        self.btn_reset = QPushButton("↺")
        self.btn_reset.clicked.connect(self.reset_timer)
        self.btn_time = QPushButton("时长")
        self.btn_time.clicked.connect(self._show_duration_menu)
        self.btn_sub_min = QPushButton("-1m")
        self.btn_sub_min.clicked.connect(lambda: self.adjust_remaining(-60))
        self.btn_add_min = QPushButton("+1m")
        self.btn_add_min.clicked.connect(lambda: self.adjust_remaining(60))
        self.btn_lock = QPushButton("可拖动")
        self.btn_lock.clicked.connect(self.toggle_lock)
        self.btn_settings = QPushButton("设置")
        self.btn_settings.clicked.connect(self.open_settings)
        self.ppt_badge = QLabel("PPT监听")
        self.ppt_badge.setStyleSheet("color: #93C5FD; font-size: 11px; padding: 0 4px;")

        for w in (
            self.btn_play, self.btn_reset, self.btn_time,
            self.btn_sub_min, self.btn_add_min, self.btn_lock,
            self.btn_settings, self.ppt_badge,
        ):
            bar_layout.addWidget(w)

        # 固定占位高度，彻底避免悬停时数字上下跳动
        self.control_bar.setFixedHeight(32)
        sp = self.control_bar.sizePolicy()
        sp.setRetainSizeWhenHidden(True)
        self.control_bar.setSizePolicy(sp)
        self.control_bar.setVisible(False)
        self.main_layout.addWidget(self.control_bar, 0, Qt.AlignCenter)

        self.canvas = CountdownTextWidget(self)
        self.main_layout.addWidget(self.canvas, 1, Qt.AlignCenter)

    def _setup_timers(self) -> None:
        self.tick_timer = QTimer(self)
        self.tick_timer.setInterval(1000)
        self.tick_timer.timeout.connect(self._on_tick)

        self.delay_timer = QTimer(self)
        self.delay_timer.setInterval(1000)
        self.delay_timer.timeout.connect(self._on_delay_tick)

        self.ppt_timer = QTimer(self)
        self.ppt_timer.setInterval(600)
        self.ppt_timer.timeout.connect(self._check_ppt_state)
        self.ppt_timer.start()

        self.topmost_timer = QTimer(self)
        self.topmost_timer.setInterval(1200)
        self.topmost_timer.timeout.connect(self.ensure_topmost)
        self.topmost_timer.start()

    def ensure_topmost(self) -> None:
        if self._settings_dialog is not None or self._menu_open:
            return
        if self.isVisible():
            configure_macos_floating_window(
                self,
                click_through=self.config.is_locked and self.config.click_through_when_locked,
            )
        if self.presenter_card.isVisible():
            self.presenter_card.ensure_floating()
        if self.prompter_banner.isVisible():
            configure_macos_floating_window(self.prompter_banner, click_through=True)

    def _format_time(self, seconds: int) -> str:
        neg = seconds < 0
        abs_s = abs(seconds)
        h, m, s = abs_s // 3600, (abs_s % 3600) // 60, abs_s % 60
        prefix = "-" if neg else ""
        return f"{prefix}{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{prefix}{m:02d}:{s:02d}"

    def _current_text_color(self) -> str:
        if self._is_countup():
            if self.config.duration_seconds > 0 and self.remaining_seconds >= self.config.duration_seconds:
                return self.config.overtime_color
            if self.config.duration_seconds > 0 and (self.config.duration_seconds - self.remaining_seconds) <= self.config.warning_seconds:
                return self.config.warning_color
            return self.config.text_color
        if self.remaining_seconds <= 0:
            return self.config.overtime_color
        if self.remaining_seconds <= self.config.warning_seconds:
            return self.config.warning_color
        return self.config.text_color

    def _current_presenter_color(self) -> str:
        # 演讲者屏：正常阶段固定纯白，预警/超时同步变色
        if self._is_countup():
            if self.config.duration_seconds > 0 and self.remaining_seconds >= self.config.duration_seconds:
                return self.config.overtime_color
            if self.config.duration_seconds > 0 and (self.config.duration_seconds - self.remaining_seconds) <= self.config.warning_seconds:
                return self.config.warning_color
            return "#FFFFFF"
        if self.remaining_seconds <= 0:
            return self.config.overtime_color
        if self.remaining_seconds <= self.config.warning_seconds:
            return self.config.warning_color
        return "#FFFFFF"

    def _refresh_display(self) -> None:
        time_str = self._format_time(self.remaining_seconds)
        self.canvas.update_style(
            text=time_str,
            font_family=self.config.font_family,
            font_size=self.config.font_size,
            font_bold=self.config.font_bold,
            text_color=self._current_text_color(),
            enable_stroke=self.config.enable_stroke,
            stroke_color=self.config.stroke_color,
            stroke_width=self.config.stroke_width,
        )
        self.btn_play.setText("⏸" if self.is_running else "▶")
        self._update_lock_button()
        self.ppt_badge.setVisible(self.config.auto_detect_ppt)
        if self.pending_delay_seconds > 0:
            self.ppt_badge.setText(f"等待{self.pending_delay_seconds}s")
            self.ppt_badge.setStyleSheet("color: #FBBF24; font-size: 11px; font-weight: bold; padding: 0 4px;")
        elif self._ppt_was_playing:
            self.ppt_badge.setText("PPT放映中")
            self.ppt_badge.setStyleSheet("color: #4ADE80; font-size: 11px; font-weight: bold; padding: 0 4px;")
        else:
            self.ppt_badge.setText("PPT监听")
            self.ppt_badge.setStyleSheet("color: #93C5FD; font-size: 11px; padding: 0 4px;")

        layout_key = (
            self.config.font_family, self.config.font_size, self.config.font_bold,
            self.config.enable_stroke, self.config.stroke_width, len(time_str) > 6,
        )
        if layout_key != self._last_layout_key:
            self._last_layout_key = layout_key
            self.adjustSize()
        self.update()
        self.presenter_card.sync_display(time_str, self._current_presenter_color(), self.config)

    def _update_lock_button(self) -> None:
        if self.config.is_locked:
            self.btn_lock.setText("已锁定")
            self.btn_lock.setProperty("locked", "true")
            self.setCursor(Qt.ArrowCursor)
        else:
            self.btn_lock.setText("可拖动")
            self.btn_lock.setProperty("locked", "false")
            self.setCursor(Qt.OpenHandCursor)
        self.btn_lock.style().unpolish(self.btn_lock)
        self.btn_lock.style().polish(self.btn_lock)

    def apply_config(self, config: AppConfig, reset_timer: bool = False) -> None:
        self.config = config
        if reset_timer:
            self.remaining_seconds = 0 if self._is_countup() else self.config.duration_seconds
        self._refresh_display()
        self.ensure_topmost()

    def _cancel_delay(self) -> None:
        if self.pending_delay_seconds > 0 or self.delay_timer.isActive():
            self.delay_timer.stop()
            self.pending_delay_seconds = 0
            self._delay_triggered_by_ppt = False

    def start_delayed_timer(self, delay_seconds: int, by_ppt: bool = False) -> None:
        if delay_seconds <= 0:
            self.start_timer()
            return
        self.pause_timer()
        self._delay_triggered_by_ppt = by_ppt
        self.pending_delay_seconds = delay_seconds
        self.delay_timer.start()
        self._refresh_display()

    def _on_delay_tick(self) -> None:
        if self._delay_triggered_by_ppt and not self._ppt_was_playing:
            self._cancel_delay()
            self._refresh_display()
            return
        if self.pending_delay_seconds > 1:
            self.pending_delay_seconds -= 1
            self._refresh_display()
        else:
            self._cancel_delay()
            self.start_timer()

    def start_timer(self) -> None:
        self._cancel_delay()
        if not self.is_running:
            self.is_running = True
            self.tick_timer.start()
            self._refresh_display()

    def pause_timer(self) -> None:
        self._cancel_delay()
        if self.is_running:
            self.is_running = False
            self.tick_timer.stop()
            self._refresh_display()

    def toggle_running(self) -> None:
        if self.is_running:
            self.pause_timer()
        else:
            self.start_timer()

    def reset_timer(self) -> None:
        self.pause_timer()
        self.remaining_seconds = 0 if self._is_countup() else self.config.duration_seconds
        self._refresh_display()

    def set_duration(self, seconds: int) -> None:
        self.config.duration_seconds = max(1, seconds)
        save_config(self.config)
        self.pause_timer()
        self.remaining_seconds = 0 if self._is_countup() else self.config.duration_seconds
        self._refresh_display()

    def adjust_remaining(self, delta: int) -> None:
        if self._is_countup():
            self.remaining_seconds = max(0, self.remaining_seconds + delta)
        elif delta < 0 and self.remaining_seconds > 0:
            self.remaining_seconds = max(0, self.remaining_seconds + delta)
        else:
            self.remaining_seconds += delta
        self._refresh_display()

    def toggle_lock(self) -> None:
        self.config.is_locked = not self.config.is_locked
        save_config(self.config)
        if self.config.is_locked and self.config.click_through_when_locked:
            self._hovered = False
            self._update_control_bar_visibility()
        self._update_lock_button()
        self.ensure_topmost()

    def toggle_visibility(self) -> None:
        if self.isVisible() or self.presenter_card.isVisible():
            self.hide()
            self.presenter_card.hide()
        else:
            self.show()
            self.ensure_topmost()

    def _on_tick(self) -> None:
        if self._is_countup():
            self.remaining_seconds += 1
        elif self.remaining_seconds > 0:
            self.remaining_seconds -= 1
        elif self.config.overtime_count_up:
            self.remaining_seconds -= 1
        else:
            self.pause_timer()
        self._refresh_display()

    # ==================== 双屏联动（macOS：副屏默认观众全屏，主屏默认演讲者视图） ====================

    def _get_dual_screens(self) -> tuple[QScreen | None, QScreen | None]:
        screens = QGuiApplication.screens()
        if len(screens) < 2:
            return None, None
        primary = QGuiApplication.primaryScreen()
        secondary = next((s for s in screens if s != primary), None)
        return secondary, primary  # (观众扩展副屏, 演讲者主屏)

    def _apply_dual_screen(self) -> None:
        mode = self.config.dual_screen_mode
        aud_scr, pres_scr = self._get_dual_screens()
        if aud_scr is None or pres_scr is None or mode == "off":
            if self.presenter_card.isVisible():
                self.presenter_card.hide()
            if not self.isVisible():
                self.show()
            return

        if mode in ("both", "audience_only"):
            if self._saved_pos_before_follow is None:
                self._saved_pos_before_follow = (self.x(), self.y())
            src_geo = pres_scr.geometry()
            dst_geo = aud_scr.geometry()
            rel_x = min(1.0, max(0.0, (self._saved_pos_before_follow[0] - src_geo.x()) / max(1, src_geo.width() - self.width())))
            rel_y = min(1.0, max(0.0, (self._saved_pos_before_follow[1] - src_geo.y()) / max(1, src_geo.height() - self.height())))
            self.move(
                int(dst_geo.x() + rel_x * max(0, dst_geo.width() - self.width())),
                int(dst_geo.y() + rel_y * max(0, dst_geo.height() - self.height())),
            )
            if not self.isVisible():
                self.show()

        if mode in ("both", "presenter_only"):
            self.presenter_card.sync_display(self._format_time(self.remaining_seconds), self._current_presenter_color(), self.config)
            if not self.presenter_card.isVisible():
                self.presenter_card.place_on_screen(pres_scr)
                self.presenter_card.show()
            if mode == "presenter_only" and self.isVisible():
                self.hide()
        else:
            if self.presenter_card.isVisible():
                self.presenter_card.hide()

    def _restore_after_ppt(self) -> None:
        if self.presenter_card.isVisible():
            self.presenter_card.hide()
        if self._saved_pos_before_follow is not None:
            self.move(*self._saved_pos_before_follow)
            self._saved_pos_before_follow = None
        if self.config.hide_when_not_presenting:
            self.hide()
        elif not self.isVisible():
            self.show()
            self.ensure_topmost()

    def _check_ppt_state(self) -> None:
        if self._settings_dialog is not None:
            return
        if not self.config.auto_detect_ppt:
            if self._ppt_was_playing:
                self._ppt_was_playing = False
                self._restore_after_ppt()
            return

        playing = is_presentation_playing()
        if playing and not self._ppt_was_playing:
            if self.config.auto_reset_on_ppt_start:
                self.remaining_seconds = 0 if self._is_countup() else self.config.duration_seconds
            self._apply_dual_screen()
            self.ensure_topmost()
            if self.config.enable_start_delay and self.config.start_delay_seconds > 0:
                self.start_delayed_timer(self.config.start_delay_seconds, by_ppt=True)
            else:
                self.start_timer()
        elif not playing and self._ppt_was_playing:
            self._cancel_delay()
            self._restore_after_ppt()
            if self.config.on_ppt_exit == "pause_and_reset":
                self.reset_timer()
            elif self.config.on_ppt_exit == "pause":
                self.pause_timer()

        self._ppt_was_playing = playing
        self._refresh_display()

    # ==================== 手机遥控与场控提词 ====================

    def _sync_remote_server(self) -> None:
        if self.config.enable_remote_control:
            if not self.remote_server.is_running or self.remote_server.port != self.config.remote_port:
                self.remote_server.start(self.config.remote_port, self.config.remote_pin)
            else:
                self.remote_server.update_pin(self.config.remote_pin)
        else:
            self.remote_server.stop()

    def _build_remote_state(self) -> dict:
        return {
            "time": self._format_time(self.remaining_seconds),
            "running": self.is_running,
            "delay": self.pending_delay_seconds,
            "mode": self.config.timer_mode,
            "visible": self.isVisible() or self.presenter_card.isVisible(),
            "locked": self.config.is_locked,
            "ppt": self._ppt_was_playing,
            "color": self.config.text_color,
            "prompter": self.prompter_banner.current_message,
            "presets": self.config.preset_minutes,
        }

    def _emit_remote_action(self, cmd: str, val: str) -> None:
        self.remote_action_received.emit(cmd, val)

    def _execute_remote_action(self, cmd: str, val: str) -> None:
        if cmd == "toggle_play":
            self.toggle_running()
        elif cmd == "reset":
            self.reset_timer()
        elif cmd == "add_min":
            self.adjust_remaining(60)
        elif cmd == "sub_min":
            self.adjust_remaining(-60)
        elif cmd == "toggle_visible":
            self.toggle_visibility()
        elif cmd == "set_duration" and val.isdigit():
            self.set_duration(int(val))
        elif cmd == "set_color" and val:
            self.config.text_color = val
            save_config(self.config)
            self._refresh_display()
        elif cmd == "prompter_send":
            self._show_prompter(val)
        elif cmd == "prompter_clear":
            self._prompter_hide_timer.stop()
            self.prompter_banner.hide_message()

    def _show_prompter(self, text: str) -> None:
        self._prompter_hide_timer.stop()
        msg = (text or "").strip()
        if not msg:
            self.prompter_banner.hide_message()
            return
        is_dual = len(QGuiApplication.screens()) >= 2
        if is_dual and self._ppt_was_playing:
            if self.presenter_card.isVisible():
                self.prompter_banner.show_message(msg, self.presenter_card.frameGeometry(), self.presenter_card.screen())
            else:
                scr = QGuiApplication.primaryScreen()
                g = scr.geometry()
                self.prompter_banner.show_message(msg, QRect(g.x() + g.width() // 2 - 150, g.y() + 50, 300, 60), scr)
        elif not is_dual and not self.config.show_prompter_on_single_screen:
            self.prompter_banner.hide_message()
            return
        else:
            anchor = self.frameGeometry() if self.isVisible() else QRect(100, 80, 300, 60)
            self.prompter_banner.show_message(msg, anchor, self.screen())

        if self.config.prompter_auto_hide_seconds > 0:
            self._prompter_hide_timer.start(self.config.prompter_auto_hide_seconds * 1000)

    # ==================== 交互与右键菜单 ====================

    def _show_duration_menu(self) -> None:
        self._menu_open = True
        menu = QMenu(self)
        for mins in self.config.preset_minutes:
            act = QAction(f"{mins} 分钟", self)
            act.setCheckable(True)
            act.setChecked(self.config.duration_seconds == mins * 60)
            act.triggered.connect(lambda _=False, s=mins * 60: self.set_duration(s))
            menu.addAction(act)
        menu.addSeparator()
        custom = QAction("自定义时间...", self)
        custom.triggered.connect(self._open_custom_duration)
        menu.addAction(custom)
        menu.exec(self.btn_time.mapToGlobal(QPoint(0, self.btn_time.height())))
        self._menu_open = False
        self._update_control_bar_visibility()

    def _open_custom_duration(self) -> None:
        dlg = CustomDurationDialog(self.config.duration_seconds, self)
        if dlg.exec() == QDialog.Accepted:
            self.set_duration(dlg.get_total_seconds())

    def open_settings(self) -> None:
        if self._settings_dialog is not None and self._settings_dialog.isVisible():
            self._settings_dialog.raise_()
            return

        old_dur = self.config.duration_seconds
        old_mode = self.config.timer_mode

        def _live_remote(enabled: bool, port: int, pin: str) -> str:
            if not enabled:
                self.remote_server.stop()
                return ""
            ok = self.remote_server.start(port, pin)
            return "" if ok else self.remote_server.last_error

        dlg = SettingsDialog(
            config=self.config,
            on_preview=lambda cfg: self.apply_config(cfg, reset_timer=False),
            on_remote_live=_live_remote,
            parent=self,
        )
        self._settings_dialog = dlg
        try:
            accepted = dlg.exec() == QDialog.Accepted
            new_cfg = dlg.get_config() if accepted else None
        finally:
            self._settings_dialog = None

        if new_cfg is not None:
            self.config = new_cfg
            if self.config.timer_mode != old_mode or self.config.duration_seconds != old_dur:
                self._cancel_delay()
                self.remaining_seconds = 0 if self._is_countup() else self.config.duration_seconds
            save_config(self.config)
            self._sync_remote_server()
            self._refresh_display()
            if self.config.hide_when_not_presenting and not self._ppt_was_playing:
                self.hide()
        self.ensure_topmost()

    def _update_control_bar_visibility(self) -> None:
        self.control_bar.setVisible(self._hovered or self._menu_open or self._dragging)
        self.update()

    def _confirm_leave(self) -> None:
        if self._dragging or self._menu_open:
            return
        if not self.frameGeometry().contains(QCursor.pos()):
            self._hovered = False
            self._update_control_bar_visibility()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        op = self.config.bg_opacity
        if self._hovered and op < 30:
            bg, border = QColor(20, 22, 30, 45), QColor(255, 255, 255, 70)
        elif op > 0:
            bg = QColor(self.config.bg_color)
            bg.setAlpha(op)
            border = QColor(255, 255, 255, 35)
        else:
            painter.setBrush(QColor(0, 0, 0, 1))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(QRectF(self.canvas.geometry()).adjusted(-6, -4, 6, 4), 12, 12)
            return
        painter.setBrush(bg)
        painter.setPen(QPen(border, 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 16, 16)

    def enterEvent(self, event: QEvent) -> None:
        self._leave_timer.stop()
        if not self._hovered:
            self._hovered = True
            self._update_control_bar_visibility()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._leave_timer.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and not self.config.is_locked:
            self._dragging = True
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging and not self.config.is_locked:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.OpenHandCursor if not self.config.is_locked else Qt.ArrowCursor)
            if self._saved_pos_before_follow is None:
                self.config.pos_x = self.x()
                self.config.pos_y = self.y()
                save_config(self.config)
            self._update_control_bar_visibility()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:
        self._menu_open = True
        menu = QMenu(self)

        act_play = QAction("暂停计时" if self.is_running else "开始计时", self)
        act_play.triggered.connect(self.toggle_running)
        menu.addAction(act_play)

        if self.config.start_delay_seconds > 0:
            act_delay = QAction(f"延迟 {self.config.start_delay_seconds} 秒后开始计时", self)
            act_delay.triggered.connect(lambda: self.start_delayed_timer(self.config.start_delay_seconds, False))
        else:
            act_delay = QAction("延迟开始计时（请在设置填写秒数）", self)
            act_delay.triggered.connect(self.open_settings)
        menu.addAction(act_delay)

        act_reset = QAction("重置计时", self)
        act_reset.triggered.connect(self.reset_timer)
        menu.addAction(act_reset)

        act_add = QAction("临场 +1 分钟", self)
        act_add.triggered.connect(lambda: self.adjust_remaining(60))
        menu.addAction(act_add)

        act_sub = QAction("临场 -1 分钟", self)
        act_sub.triggered.connect(lambda: self.adjust_remaining(-60))
        menu.addAction(act_sub)

        act_delay_sw = QAction(f"放映时延迟开始（{self.config.start_delay_seconds} 秒）", self)
        act_delay_sw.setCheckable(True)
        act_delay_sw.setChecked(self.config.enable_start_delay and self.config.start_delay_seconds > 0)
        act_delay_sw.triggered.connect(self._toggle_ppt_delay)
        menu.addAction(act_delay_sw)

        time_menu = menu.addMenu("选择倒计时时长")
        for mins in self.config.preset_minutes:
            a = QAction(f"{mins} 分钟", self)
            a.triggered.connect(lambda _=False, s=mins * 60: self.set_duration(s))
            time_menu.addAction(a)
        time_menu.addSeparator()
        c_act = QAction("自定义时间...", self)
        c_act.triggered.connect(self._open_custom_duration)
        time_menu.addAction(c_act)

        menu.addSeparator()
        act_lock = QAction("解锁位置" if self.config.is_locked else "锁定位置", self)
        act_lock.triggered.connect(self.toggle_lock)
        menu.addAction(act_lock)

        act_white = QAction("纯白字体", self)
        act_white.setCheckable(True)
        act_white.setChecked(self.config.text_color.upper() == "#FFFFFF")
        act_white.triggered.connect(lambda: self._quick_color("#FFFFFF"))
        menu.addAction(act_white)

        act_black = QAction("纯黑字体", self)
        act_black.setCheckable(True)
        act_black.setChecked(self.config.text_color.upper() == "#000000")
        act_black.triggered.connect(lambda: self._quick_color("#000000"))
        menu.addAction(act_black)

        act_trans = QAction("切换完全透明背景", self)
        act_trans.setCheckable(True)
        act_trans.setChecked(self.config.bg_opacity == 0)
        act_trans.triggered.connect(self._toggle_transparent)
        menu.addAction(act_trans)

        act_set = QAction("外观、双屏与手机遥控设置...", self)
        act_set.triggered.connect(self.open_settings)
        menu.addAction(act_set)

        menu.addSeparator()
        act_hide = QAction("隐藏到顶部菜单栏", self)
        act_hide.triggered.connect(self.hide)
        menu.addAction(act_hide)
        act_quit = QAction("退出程序", self)
        act_quit.triggered.connect(self.quit_requested.emit)
        menu.addAction(act_quit)

        menu.exec(event.globalPos())
        self._menu_open = False
        self._update_control_bar_visibility()

    def _toggle_ppt_delay(self) -> None:
        if self.config.start_delay_seconds <= 0:
            self.open_settings()
            return
        self.config.enable_start_delay = not self.config.enable_start_delay
        save_config(self.config)

    def _quick_color(self, hex_color: str) -> None:
        self.config.text_color = hex_color
        save_config(self.config)
        self._refresh_display()

    def _toggle_transparent(self) -> None:
        self.config.bg_opacity = 160 if self.config.bg_opacity == 0 else 0
        save_config(self.config)
        self.update()

    def closeEvent(self, event) -> None:
        self.remote_server.stop()
        self.prompter_banner.close()
        self.presenter_card.close()
        super().closeEvent(event)
