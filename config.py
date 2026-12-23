"""配置管理模块：负责倒计时卡片外观、时长、双屏、延迟与手机遥控设置的 JSON 持久化。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"


@dataclass
class AppConfig:
    """应用程序配置数据结构（与 Windows 最终遥控版功能对齐）。"""

    # 计时基础设置
    timer_mode: str = "countdown"  # countdown（倒计时） | countup（正计时）
    duration_seconds: int = 300
    preset_minutes: list[int] = field(default_factory=lambda: [1, 3, 5, 10, 15, 20, 30])
    warning_seconds: int = 60
    overtime_count_up: bool = True

    # 位置与锁定穿透状态
    pos_x: int = 100
    pos_y: int = 80
    presenter_pos_x: int | None = None
    presenter_pos_y: int | None = None
    is_locked: bool = False
    click_through_when_locked: bool = True

    # 外观与字体设置（macOS 默认优先苹方字体）
    font_family: str = "PingFang SC"
    font_size: int = 64
    font_bold: bool = True
    text_color: str = "#FFFFFF"
    warning_color: str = "#FFB300"
    overtime_color: str = "#FF4D4F"

    # 背景与文字描边
    bg_opacity: int = 0  # 0 = 完全透明，范围 0 ~ 230
    bg_color: str = "#141418"
    enable_stroke: bool = True
    stroke_color: str = "#000000"
    stroke_width: float = 2.5

    # PPT / Keynote 全屏放映与双屏联动设置
    auto_detect_ppt: bool = True
    auto_reset_on_ppt_start: bool = True
    enable_start_delay: bool = True
    start_delay_seconds: int = 0
    on_ppt_exit: str = "pause_and_reset"  # pause_and_reset | pause | keep_running
    dual_screen_mode: str = "both"  # both | presenter_only | audience_only | off
    hide_when_not_presenting: bool = False

    # 局域网手机遥控与场控提词设置
    enable_remote_control: bool = False
    remote_port: int = 18666
    remote_pin: str = ""
    show_prompter_on_single_screen: bool = True
    prompter_auto_hide_seconds: int = 0


def load_config(path: Path = CONFIG_PATH) -> AppConfig:
    """加载本地 config.json 配置，缺失字段自动补默认值。"""
    if not path.exists():
        return AppConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            return AppConfig()
        defaults = asdict(AppConfig())
        merged = {k: raw.get(k, v) for k, v in defaults.items()}
        return AppConfig(**merged)
    except Exception:
        return AppConfig()


def save_config(config: AppConfig, path: Path = CONFIG_PATH) -> None:
    """以无 BOM UTF-8 写入 config.json。"""
    try:
        path.write_text(
            json.dumps(asdict(config), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass
