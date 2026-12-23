"""macOS PPT 倒计时小卡片入口：单实例防重复启动 + 顶部菜单栏托盘图标管理。"""

from __future__ import annotations

import socket
import sys
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from config import load_config, save_config
from countdown_widget import CountdownCardWindow

SINGLE_INSTANCE_KEY = "ppt_countdown_mac_single_instance"


def create_tray_icon() -> QIcon:
    """绘制简洁时钟图标用于 macOS 顶部菜单栏。"""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setBrush(QColor("#2563EB"))
    p.setPen(QPen(QColor("#FFFFFF"), 3))
    p.drawEllipse(4, 4, size - 8, size - 8)
    p.setPen(QPen(QColor("#FFFFFF"), 4.5, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(32, 32, 32, 16)
    p.drawLine(32, 32, 44, 38)
    p.end()
    return QIcon(pixmap)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("PPT倒计时小卡片")
    app.setQuitOnLastWindowClosed(False)

    # 单实例防重复启动：若已有实例在运行则发信号唤出后退出
    probe = QLocalSocket()
    probe.connectToServer(SINGLE_INSTANCE_KEY)
    if probe.waitForConnected(200):
        probe.write(b"SHOW")
        probe.flush()
        probe.waitForBytesWritten(200)
        probe.disconnectFromServer()
        return 0

    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
    ipc_server = QLocalServer()
    ipc_server.listen(SINGLE_INSTANCE_KEY)

    config = load_config()
    window = CountdownCardWindow(config)

    def _bring_to_front() -> None:
        window.show()
        window.ensure_topmost()

    def _on_ipc_connection() -> None:
        conn = ipc_server.nextPendingConnection()
        if conn:
            conn.readyRead.connect(lambda: (_bring_to_front(), conn.close()))

    ipc_server.newConnection.connect(_on_ipc_connection)

    # macOS 顶部菜单栏图标与菜单
    tray = QSystemTrayIcon(create_tray_icon(), app)
    tray.setToolTip("PPT 倒计时小卡片（macOS 版）")

    menu = QMenu()
    act_show = QAction("显示 / 置顶卡片", menu)
    act_show.triggered.connect(_bring_to_front)
    menu.addAction(act_show)

    act_play = QAction("开始 / 暂停计时", menu)
    act_play.triggered.connect(window.toggle_running)
    menu.addAction(act_play)

    act_reset = QAction("重置计时", menu)
    act_reset.triggered.connect(window.reset_timer)
    menu.addAction(act_reset)

    act_add = QAction("临场 +1 分钟", menu)
    act_add.triggered.connect(lambda: window.adjust_remaining(60))
    menu.addAction(act_add)

    act_sub = QAction("临场 -1 分钟", menu)
    act_sub.triggered.connect(lambda: window.adjust_remaining(-60))
    menu.addAction(act_sub)

    menu.addSeparator()
    act_lock = QAction("锁定 / 解锁位置", menu)
    act_lock.triggered.connect(window.toggle_lock)
    menu.addAction(act_lock)

    def _reset_pos() -> None:
        window.move(100, 80)
        window.config.pos_x = 100
        window.config.pos_y = 80
        save_config(window.config)
        _bring_to_front()

    act_pos = QAction("复位卡片到屏幕左上角", menu)
    act_pos.triggered.connect(_reset_pos)
    menu.addAction(act_pos)

    menu.addSeparator()
    act_set = QAction("设置（外观 / 双屏 / 手机遥控）...", menu)
    act_set.triggered.connect(window.open_settings)
    menu.addAction(act_set)

    act_quit = QAction("退出程序", menu)
    act_quit.triggered.connect(app.quit)
    menu.addAction(act_quit)

    tray.setContextMenu(menu)
    tray.show()

    if not config.hide_when_not_presenting:
        window.show()
        window.ensure_topmost()

    window.quit_requested.connect(app.quit)
    app.aboutToQuit.connect(lambda: (window.close(), ipc_server.close()))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
