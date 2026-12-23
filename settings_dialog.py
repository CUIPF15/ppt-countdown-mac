"""macOS 版设置窗口（支持实时预览、正/倒计时、双屏模式、延迟计时与手机遥控二维码）。"""

from __future__ import annotations

from copy import deepcopy
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFontComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from config import AppConfig
from remote_server import get_local_ipv4_list, render_qr_pixmap


def _style_color_button(btn: QPushButton, hex_color: str) -> None:
    c = QColor(hex_color)
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    fg = "#111111" if lum > 150 else "#FFFFFF"
    btn.setText(hex_color.upper())
    btn.setStyleSheet(
        f"QPushButton {{ background-color: {hex_color}; color: {fg}; "
        f"border: 1px solid #666; border-radius: 4px; padding: 4px 10px; font-weight: bold; }}"
    )


class SettingsDialog(QDialog):
    """倒计时小卡片设置对话框（macOS 适配版）。"""

    def __init__(
        self,
        config: AppConfig,
        on_preview: Callable[[AppConfig], None],
        on_remote_live: Callable[[bool, int, str], str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("PPT 倒计时小卡片 - 设置（macOS 版）")
        self.setMinimumWidth(500)
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)

        self._original = deepcopy(config)
        self._draft = deepcopy(config)
        self._on_preview = on_preview
        self._on_remote_live = on_remote_live
        self._loading = False

        self._init_ui()
        self._load_values()
        self._connect_signals()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_appearance_tab(), "外观与字体")
        self.tabs.addTab(self._build_timer_tab(), "计时与时长")
        self.tabs.addTab(self._build_ppt_tab(), "PPT 与双屏")
        self.tabs.addTab(self._build_remote_tab(), "手机遥控与提词")
        root.addWidget(self.tabs)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.btn_reset_default = QPushButton("恢复默认样式")
        self.btn_cancel = QPushButton("取消")
        self.btn_ok = QPushButton("保存并应用")
        self.btn_ok.setDefault(True)
        self.btn_ok.setStyleSheet(
            "QPushButton { background-color: #2563EB; color: white; border: none; "
            "border-radius: 5px; padding: 6px 16px; font-weight: bold; }"
        )
        btn_row.addWidget(self.btn_reset_default)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_ok)
        root.addLayout(btn_row)

    def _build_appearance_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        font_group = QGroupBox("字体与颜色")
        font_form = QFormLayout(font_group)

        self.font_combo = QFontComboBox()
        font_form.addRow("显示字体：", self.font_combo)

        size_row = QHBoxLayout()
        self.size_slider = QSlider(Qt.Horizontal)
        self.size_slider.setRange(24, 180)
        self.size_spin = QSpinBox()
        self.size_spin.setRange(24, 180)
        self.size_spin.setSuffix(" pt")
        size_row.addWidget(self.size_slider, 1)
        size_row.addWidget(self.size_spin)
        font_form.addRow("字体大小：", size_row)

        self.bold_check = QCheckBox("使用粗体显示")
        font_form.addRow("", self.bold_check)

        self.btn_text_color = QPushButton()
        font_form.addRow("正常字体颜色：", self.btn_text_color)

        quick_row = QHBoxLayout()
        for label, hv in [
            ("纯白", "#FFFFFF"),
            ("亮黄", "#FFE066"),
            ("天蓝", "#38BDF8"),
            ("翠绿", "#4ADE80"),
            ("珊瑚红", "#FB7185"),
            ("纯黑", "#000000"),
        ]:
            qb = QPushButton(label)
            qb.setFixedHeight(24)
            c = QColor(hv)
            fg = "#111" if (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) > 150 else "#FFF"
            qb.setStyleSheet(
                f"QPushButton {{ background: {hv}; color: {fg}; border: 1px solid #888; "
                f"border-radius: 3px; font-size: 11px; padding: 0 6px; }}"
            )
            qb.clicked.connect(lambda _=False, v=hv: self._set_text_color(v))
            quick_row.addWidget(qb)
        font_form.addRow("快捷颜色：", quick_row)

        self.btn_warning_color = QPushButton()
        font_form.addRow("最后预警颜色：", self.btn_warning_color)

        self.btn_overtime_color = QPushButton()
        font_form.addRow("超时提醒颜色：", self.btn_overtime_color)
        layout.addWidget(font_group)

        bg_group = QGroupBox("透明度与文字描边")
        bg_form = QFormLayout(bg_group)

        op_row = QHBoxLayout()
        self.opacity_slider = QSlider(Qt.Horizontal)
        self.opacity_slider.setRange(0, 230)
        self.opacity_label = QLabel("0%（完全透明）")
        self.opacity_label.setMinimumWidth(110)
        op_row.addWidget(self.opacity_slider, 1)
        op_row.addWidget(self.opacity_label)
        bg_form.addRow("背景不透明度：", op_row)

        self.btn_bg_color = QPushButton()
        bg_form.addRow("卡片背景颜色：", self.btn_bg_color)

        self.stroke_check = QCheckBox("开启文字描边（全透明时在白/黑底 PPT 上均清晰）")
        bg_form.addRow("", self.stroke_check)

        stroke_row = QHBoxLayout()
        self.btn_stroke_color = QPushButton()
        self.stroke_width_spin = QDoubleSpinBox()
        self.stroke_width_spin.setRange(0.5, 10.0)
        self.stroke_width_spin.setSingleStep(0.5)
        self.stroke_width_spin.setSuffix(" px")
        stroke_row.addWidget(self.btn_stroke_color)
        stroke_row.addWidget(QLabel("粗细："))
        stroke_row.addWidget(self.stroke_width_spin)
        bg_form.addRow("描边样式：", stroke_row)
        layout.addWidget(bg_group)
        layout.addStretch()
        return page

    def _build_timer_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        group = QGroupBox("计时参数")
        form = QFormLayout(group)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("倒计时（从设定时长倒数至 00:00）", "countdown")
        self.mode_combo.addItem("正计时（从 00:00 向上计时，达目标时长变红）", "countup")
        form.addRow("计时模式：", self.mode_combo)

        dur_row = QHBoxLayout()
        self.min_spin = QSpinBox()
        self.min_spin.setRange(0, 999)
        self.min_spin.setSuffix(" 分")
        self.sec_spin = QSpinBox()
        self.sec_spin.setRange(0, 59)
        self.sec_spin.setSuffix(" 秒")
        dur_row.addWidget(self.min_spin)
        dur_row.addWidget(self.sec_spin)
        form.addRow("默认/目标时长：", dur_row)

        self.presets_edit = QLineEdit()
        form.addRow("快捷时长(分)：", self.presets_edit)

        self.warn_spin = QSpinBox()
        self.warn_spin.setRange(0, 3600)
        self.warn_spin.setSuffix(" 秒")
        form.addRow("变色预警阈值：", self.warn_spin)

        self.overtime_check = QCheckBox("倒计时归零后继续超时正计时（如 -00:10）")
        form.addRow("超时行为：", self.overtime_check)

        layout.addWidget(group)
        layout.addStretch()
        return page

    def _build_ppt_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        group = QGroupBox("Keynote / PowerPoint / WPS 全屏联动与双屏")
        form = QFormLayout(group)

        self.auto_detect_check = QCheckBox("开启全屏放映自动计时（支持 Keynote / PowerPoint / WPS）")
        form.addRow(self.auto_detect_check)

        self.auto_reset_check = QCheckBox("每次进入全屏放映时自动重置为初始时长")
        form.addRow(self.auto_reset_check)

        self.hide_idle_check = QCheckBox("非放映时自动隐藏到顶部菜单栏（放映时自动现身）")
        form.addRow(self.hide_idle_check)

        delay_row = QHBoxLayout()
        self.enable_delay_check = QCheckBox("放映延迟计时：")
        self.delay_spin = QSpinBox()
        self.delay_spin.setRange(0, 300)
        self.delay_spin.setSuffix(" 秒")
        delay_row.addWidget(self.enable_delay_check)
        delay_row.addWidget(self.delay_spin)
        delay_row.addStretch()
        form.addRow(delay_row)

        self.dual_mode_combo = QComboBox()
        self.dual_mode_combo.addItem("双屏同时显示（副屏自定义色 + 主屏纯白/预警变色）", "both")
        self.dual_mode_combo.addItem("仅演讲者屏显示（对观众大屏隐藏）", "presenter_only")
        self.dual_mode_combo.addItem("仅观众屏显示（主卡片跟随到扩展副屏）", "audience_only")
        self.dual_mode_combo.addItem("关闭双屏跟随（停留在原位不动）", "off")
        form.addRow("双屏显示模式：", self.dual_mode_combo)

        self.exit_action_combo = QComboBox()
        self.exit_action_combo.addItem("暂停并重置为初始时长", "pause_and_reset")
        self.exit_action_combo.addItem("仅暂停（保留剩余时间）", "pause")
        self.exit_action_combo.addItem("不做处理（继续计时）", "keep_running")
        form.addRow("退出放映时：", self.exit_action_combo)

        self.click_through_check = QCheckBox("锁定位置后开启鼠标穿透（点击顶部菜单栏图标可随时解锁）")
        form.addRow(self.click_through_check)

        layout.addWidget(group)
        layout.addStretch()
        return page

    def _build_remote_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        group = QGroupBox("局域网手机遥控与场控提词（Mac 连手机热点即可用）")
        form = QFormLayout(group)

        top_row = QHBoxLayout()
        self.remote_enable_check = QCheckBox("开启局域网手机遥控与提词")
        self.remote_status_label = QLabel("● 未开启")
        self.remote_status_label.setStyleSheet("color: #666;")
        top_row.addWidget(self.remote_enable_check)
        top_row.addStretch()
        top_row.addWidget(self.remote_status_label)
        form.addRow(top_row)

        port_row = QHBoxLayout()
        self.remote_port_spin = QSpinBox()
        self.remote_port_spin.setRange(1024, 65535)
        self.remote_pin_edit = QLineEdit()
        self.remote_pin_edit.setPlaceholderText("可选口令（留空免密）")
        self.remote_pin_edit.setMaxLength(12)
        port_row.addWidget(QLabel("端口："))
        port_row.addWidget(self.remote_port_spin)
        port_row.addWidget(QLabel("口令："))
        port_row.addWidget(self.remote_pin_edit, 1)
        form.addRow(port_row)

        ip_row = QHBoxLayout()
        self.ip_combo = QComboBox()
        self.btn_refresh_ip = QPushButton("刷新 IP")
        self.btn_copy_url = QPushButton("复制网址")
        ip_row.addWidget(self.ip_combo, 1)
        ip_row.addWidget(self.btn_refresh_ip)
        ip_row.addWidget(self.btn_copy_url)
        form.addRow("本机局域网IP：", ip_row)

        self.url_edit = QLineEdit()
        self.url_edit.setReadOnly(True)
        form.addRow("手机访问网址：", self.url_edit)

        qr_row = QHBoxLayout()
        self.qr_label = QLabel()
        self.qr_label.setFixedSize(156, 156)
        self.qr_label.setAlignment(Qt.AlignCenter)
        self.qr_label.setStyleSheet("background: white; border: 1px solid #999;")
        qr_row.addWidget(self.qr_label)

        right_col = QVBoxLayout()
        tip = QLabel(
            "用手机自带浏览器（Safari / Chrome）\n"
            "扫码或输入左侧网址即可遥控。\n"
            "若连的是公共 Wi-Fi 且打不开，建议\n"
            "Mac 直接连手机个人热点（免流量）。"
        )
        tip.setStyleSheet("color: #666; font-size: 12px;")
        right_col.addWidget(tip)

        self.prompter_single_check = QCheckBox("单屏模式下显示提词横幅\n（双屏放映时始终仅在演讲者屏显示）")
        right_col.addWidget(self.prompter_single_check)

        auto_row = QHBoxLayout()
        auto_row.addWidget(QLabel("提词自动消失："))
        self.prompter_hide_spin = QSpinBox()
        self.prompter_hide_spin.setRange(0, 300)
        self.prompter_hide_spin.setSuffix(" 秒(0=手动)")
        auto_row.addWidget(self.prompter_hide_spin)
        right_col.addLayout(auto_row)
        right_col.addStretch()
        qr_row.addLayout(right_col, 1)
        form.addRow(qr_row)

        layout.addWidget(group)
        layout.addStretch()
        return page

    def _load_values(self) -> None:
        self._loading = True
        cfg = self._draft
        self.font_combo.setCurrentFont(QFont(cfg.font_family))
        self.size_slider.setValue(cfg.font_size)
        self.size_spin.setValue(cfg.font_size)
        self.bold_check.setChecked(cfg.font_bold)

        _style_color_button(self.btn_text_color, cfg.text_color)
        _style_color_button(self.btn_warning_color, cfg.warning_color)
        _style_color_button(self.btn_overtime_color, cfg.overtime_color)
        _style_color_button(self.btn_bg_color, cfg.bg_color)
        _style_color_button(self.btn_stroke_color, cfg.stroke_color)

        self.opacity_slider.setValue(cfg.bg_opacity)
        self._update_opacity_label(cfg.bg_opacity)
        self.stroke_check.setChecked(cfg.enable_stroke)
        self.stroke_width_spin.setValue(cfg.stroke_width)

        m_idx = self.mode_combo.findData(cfg.timer_mode)
        if m_idx >= 0:
            self.mode_combo.setCurrentIndex(m_idx)
        self.min_spin.setValue(cfg.duration_seconds // 60)
        self.sec_spin.setValue(cfg.duration_seconds % 60)
        self.presets_edit.setText(", ".join(str(m) for m in cfg.preset_minutes))
        self.warn_spin.setValue(cfg.warning_seconds)
        self.overtime_check.setChecked(cfg.overtime_count_up)

        self.auto_detect_check.setChecked(cfg.auto_detect_ppt)
        self.auto_reset_check.setChecked(cfg.auto_reset_on_ppt_start)
        self.hide_idle_check.setChecked(cfg.hide_when_not_presenting)
        self.enable_delay_check.setChecked(cfg.enable_start_delay)
        self.delay_spin.setValue(cfg.start_delay_seconds)
        d_idx = self.dual_mode_combo.findData(cfg.dual_screen_mode)
        if d_idx >= 0:
            self.dual_mode_combo.setCurrentIndex(d_idx)
        e_idx = self.exit_action_combo.findData(cfg.on_ppt_exit)
        if e_idx >= 0:
            self.exit_action_combo.setCurrentIndex(e_idx)
        self.click_through_check.setChecked(cfg.click_through_when_locked)

        self.remote_enable_check.setChecked(cfg.enable_remote_control)
        self.remote_port_spin.setValue(cfg.remote_port)
        self.remote_pin_edit.setText(cfg.remote_pin)
        self.prompter_single_check.setChecked(cfg.show_prompter_on_single_screen)
        self.prompter_hide_spin.setValue(cfg.prompter_auto_hide_seconds)
        self._reload_ips()
        self._update_remote_status(cfg.enable_remote_control, cfg.remote_port, "")
        self._loading = False

    def _connect_signals(self) -> None:
        self.font_combo.currentFontChanged.connect(self._on_font_changed)
        self.size_slider.valueChanged.connect(self.size_spin.setValue)
        self.size_spin.valueChanged.connect(self._on_size_changed)
        self.bold_check.toggled.connect(self._on_bold_changed)

        self.btn_text_color.clicked.connect(lambda: self._pick_color("text_color", self.btn_text_color))
        self.btn_warning_color.clicked.connect(lambda: self._pick_color("warning_color", self.btn_warning_color))
        self.btn_overtime_color.clicked.connect(lambda: self._pick_color("overtime_color", self.btn_overtime_color))
        self.btn_bg_color.clicked.connect(lambda: self._pick_color("bg_color", self.btn_bg_color))
        self.btn_stroke_color.clicked.connect(lambda: self._pick_color("stroke_color", self.btn_stroke_color))

        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)
        self.stroke_check.toggled.connect(self._on_stroke_toggled)
        self.stroke_width_spin.valueChanged.connect(self._on_stroke_width_changed)

        self.remote_enable_check.toggled.connect(lambda _: self._apply_remote_live())
        self.remote_port_spin.valueChanged.connect(lambda _: (self._update_qr(), self._apply_remote_live()))
        self.ip_combo.currentIndexChanged.connect(lambda _: self._update_qr())
        self.btn_refresh_ip.clicked.connect(self._reload_ips)
        self.btn_copy_url.clicked.connect(lambda: QApplication.clipboard().setText(self.url_edit.text()))

        self.btn_reset_default.clicked.connect(self._restore_defaults)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok.clicked.connect(self._save_and_accept)

    def _reload_ips(self) -> None:
        self.ip_combo.clear()
        for ip in get_local_ipv4_list():
            self.ip_combo.addItem(ip)
        self._update_qr()

    def _update_qr(self) -> None:
        ip = self.ip_combo.currentText() or "127.0.0.1"
        port = self.remote_port_spin.value()
        url = f"http://{ip}:{port}"
        self.url_edit.setText(url)
        self.qr_label.setPixmap(render_qr_pixmap(url, 150))

    def _update_remote_status(self, enabled: bool, port: int, err: str) -> None:
        if not enabled:
            self.remote_status_label.setText("● 未开启")
            self.remote_status_label.setStyleSheet("color: #666;")
        elif not err:
            self.remote_status_label.setText(f"● 运行中(:{port})")
            self.remote_status_label.setStyleSheet("color: #16A34A; font-weight: bold;")
        else:
            self.remote_status_label.setText("● 启动失败")
            self.remote_status_label.setStyleSheet("color: #DC2626; font-weight: bold;")

    def _apply_remote_live(self) -> None:
        if self._loading:
            return
        enabled = self.remote_enable_check.isChecked()
        port = self.remote_port_spin.value()
        pin = self.remote_pin_edit.text().strip()
        err = self._on_remote_live(enabled, port, pin)
        self._update_remote_status(enabled, port, err)

    def _emit_preview(self) -> None:
        if not self._loading:
            self._on_preview(deepcopy(self._draft))

    def _on_font_changed(self, font: QFont) -> None:
        self._draft.font_family = font.family()
        self._emit_preview()

    def _on_size_changed(self, val: int) -> None:
        if self.size_slider.value() != val:
            self.size_slider.blockSignals(True)
            self.size_slider.setValue(val)
            self.size_slider.blockSignals(False)
        self._draft.font_size = val
        self._emit_preview()

    def _on_bold_changed(self, checked: bool) -> None:
        self._draft.font_bold = checked
        self._emit_preview()

    def _set_text_color(self, hex_color: str) -> None:
        self._draft.text_color = hex_color
        _style_color_button(self.btn_text_color, hex_color)
        self._emit_preview()

    def _pick_color(self, attr: str, btn: QPushButton) -> None:
        chosen = QColorDialog.getColor(QColor(getattr(self._draft, attr)), self, "选择颜色")
        if chosen.isValid():
            hv = chosen.name()
            setattr(self._draft, attr, hv)
            _style_color_button(btn, hv)
            self._emit_preview()

    def _update_opacity_label(self, val: int) -> None:
        pct = round(val / 255 * 100)
        self.opacity_label.setText(f"{pct}%{'（完全透明）' if val == 0 else ''}")

    def _on_opacity_changed(self, val: int) -> None:
        self._draft.bg_opacity = val
        self._update_opacity_label(val)
        self._emit_preview()

    def _on_stroke_toggled(self, checked: bool) -> None:
        self._draft.enable_stroke = checked
        self._emit_preview()

    def _on_stroke_width_changed(self, val: float) -> None:
        self._draft.stroke_width = val
        self._emit_preview()

    def _restore_defaults(self) -> None:
        default_cfg = AppConfig()
        default_cfg.pos_x = self._draft.pos_x
        default_cfg.pos_y = self._draft.pos_y
        default_cfg.is_locked = self._draft.is_locked
        self._draft = default_cfg
        self._load_values()
        self._emit_preview()

    def _save_and_accept(self) -> None:
        self._draft.timer_mode = str(self.mode_combo.currentData())
        self._draft.duration_seconds = max(1, self.min_spin.value() * 60 + self.sec_spin.value())
        presets = [
            int(tok.strip())
            for tok in self.presets_edit.text().replace("，", ",").split(",")
            if tok.strip().isdigit() and int(tok.strip()) > 0
        ]
        self._draft.preset_minutes = presets or [1, 3, 5, 10, 15, 20, 30]
        self._draft.warning_seconds = self.warn_spin.value()
        self._draft.overtime_count_up = self.overtime_check.isChecked()

        self._draft.auto_detect_ppt = self.auto_detect_check.isChecked()
        self._draft.auto_reset_on_ppt_start = self.auto_reset_check.isChecked()
        self._draft.hide_when_not_presenting = self.hide_idle_check.isChecked()
        self._draft.enable_start_delay = self.enable_delay_check.isChecked()
        self._draft.start_delay_seconds = self.delay_spin.value()
        self._draft.dual_screen_mode = str(self.dual_mode_combo.currentData())
        self._draft.on_ppt_exit = str(self.exit_action_combo.currentData())
        self._draft.click_through_when_locked = self.click_through_check.isChecked()

        self._draft.enable_remote_control = self.remote_enable_check.isChecked()
        self._draft.remote_port = self.remote_port_spin.value()
        self._draft.remote_pin = self.remote_pin_edit.text().strip()
        self._draft.show_prompter_on_single_screen = self.prompter_single_check.isChecked()
        self._draft.prompter_auto_hide_seconds = self.prompter_hide_spin.value()
        self.accept()

    def reject(self) -> None:
        self._on_preview(deepcopy(self._original))
        super().reject()

    def get_config(self) -> AppConfig:
        return deepcopy(self._draft)
