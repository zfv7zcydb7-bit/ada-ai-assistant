"""Jarvis 結果彈窗：顯示摘要、一鍵打開相關連結／檔案。"""

from __future__ import annotations

import threading
from typing import Callable

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .actions import LinkItem, open_links, open_url


class ResultsPanel(QWidget):
    """置頂結果卡：正文 + 連結按鈕。"""

    closed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._lock = threading.Lock()
        self._pending = None  # (title, body, links, auto_open)

        self.setWindowTitle("Ada AI Assistant")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setMinimumSize(420, 360)
        self.resize(520, 480)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        self.title_label = QLabel("Ada AI Assistant")
        title_font = QFont()
        title_font.setPointSize(12)
        title_font.setBold(True)
        self.title_label.setFont(title_font)
        root.addWidget(self.title_label)

        self.body = QTextEdit()
        self.body.setReadOnly(True)
        self.body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        root.addWidget(self.body)

        self.links_host = QWidget()
        self.links_layout = QVBoxLayout(self.links_host)
        self.links_layout.setContentsMargins(0, 0, 0, 0)
        self.links_layout.setSpacing(6)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.links_host)
        scroll.setMaximumHeight(160)
        root.addWidget(scroll)

        row = QHBoxLayout()
        self.open_all_btn = QPushButton("全部打開")
        self.open_all_btn.clicked.connect(self._open_all)
        self.close_btn = QPushButton("關閉")
        self.close_btn.clicked.connect(self.hide)
        row.addWidget(self.open_all_btn)
        row.addStretch(1)
        row.addWidget(self.close_btn)
        root.addLayout(row)

        self._links: list[LinkItem] = []

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._drain)
        self._timer.start(120)

    def show_result(
        self,
        title: str,
        body: str,
        links: list[LinkItem] | None = None,
        auto_open: bool = False,
    ) -> None:
        """可從任何線程呼叫。"""
        with self._lock:
            self._pending = (title, body, list(links or []), auto_open)

    def _drain(self) -> None:
        with self._lock:
            pending = self._pending
            self._pending = None
        if pending is None:
            return
        title, body, links, auto_open = pending
        self._apply(title, body, links, auto_open)

    def _apply(self, title: str, body: str, links: list[LinkItem], auto_open: bool) -> None:
        self.title_label.setText(title or "Ada AI Assistant")
        self.body.setPlainText(body or "")
        try:
            self.body.setMarkdown(body or "")
        except Exception:
            self.body.setPlainText(body or "")
        self._links = links

        while self.links_layout.count():
            item = self.links_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not links:
            tip = QLabel("呢次回覆冇可用連結。")
            tip.setStyleSheet("color: gray;")
            self.links_layout.addWidget(tip)
            self.open_all_btn.setEnabled(False)
        else:
            self.open_all_btn.setEnabled(True)
            for i, link in enumerate(links, 1):
                label = link.title if link.title != link.url else f"連結 {i}"
                if len(label) > 48:
                    label = label[:45] + "…"
                btn = QPushButton(f"打開 · {label}")
                btn.setToolTip(link.url)
                btn.clicked.connect(lambda _=False, u=link.url: open_url(u))
                self.links_layout.addWidget(btn)

        self.show()
        self.raise_()
        self.activateWindow()
        if auto_open and links:
            open_links(links, limit=5)

    def _open_all(self) -> None:
        open_links(self._links, limit=8)

    def closeEvent(self, event) -> None:
        self.closed.emit()
        event.accept()


class PanelBridge:
    def __init__(self):
        self._panel = None
        self._lock = threading.Lock()

    def bind(self, panel: ResultsPanel) -> None:
        with self._lock:
            self._panel = panel

    def show(
        self,
        title: str,
        body: str,
        links: list[LinkItem] | None = None,
        auto_open: bool = False,
    ) -> None:
        """改送去圖譜 HUD「總結」分頁，唔再彈額外視窗。"""
        try:
            from .graph_bridge import push_brief

            push_brief(title, body, links)
        except Exception as exc:
            print(f"[panel] HUD 總結：{exc}")
        # auto_open 忽略：連結改由總結分頁手動打開
