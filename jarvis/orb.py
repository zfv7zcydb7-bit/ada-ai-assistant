"""Jarvis 桌面存在感：半透明置頂藍色光團（VTuber 風格）。"""

from __future__ import annotations

import math
import os
import random
import threading
from typing import Callable

from PyQt6.QtCore import QPoint, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import QApplication, QMenu, QWidget

STATE_LABELS = {
    "idle": "待命中",
    "listening": "等待輸入中",
    "thinking": "思考中",
    "speaking": "回應中",
    "vision": "螢幕協助中",
    "browser": "瀏覽器操作中",
    "phone": "代打電話中",
}


class OrbWidget(QWidget):
    """可拖曳、置頂、透明背景的藍色能量光團。"""

    closed = pyqtSignal()
    moved = pyqtSignal()
    toggled_chat = pyqtSignal()
    minimized_changed = pyqtSignal(bool)

    def __init__(self, size: int = 440):
        # 大畫布 + 透明邊：光暈唔會撞到正方形邊界；狀態字叠喺光環正下方
        super().__init__()
        self._size = size
        self._state = "idle"
        self._energy = 0.0
        self._smooth_energy = 0.0
        self._phase = 0.0
        self._reveal = 1.0
        self._shown_label = STATE_LABELS["idle"]
        self._lock = threading.Lock()
        self._pending = ("idle", 0.0)
        self._drag_origin: QPoint | None = None
        self._press_global: QPoint | None = None
        self._dragging = False
        self._click_armed = False
        self._swallow_click = False
        self._minimized = False
        self._pinned = True
        self._muted = False
        self._full_size = size
        self._mini_size = 76
        self._min_btn = QRect()
        self._particles = [
            {
                "angle": random.uniform(0, math.tau),
                "radius": random.uniform(42, 88),
                "speed": random.uniform(0.4, 1.2),
                "size": random.uniform(1.5, 3.5),
            }
            for _ in range(28)
        ]

        self.setFixedSize(size, size)
        self.setWindowTitle("Ada AI Assistant")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setToolTip("Ada · 單擊開／關對話欄；雙擊縮小；拖去移動；右鍵更多")

        screen = QApplication.primaryScreen().availableGeometry()
        self.move(screen.right() - size - 12, screen.bottom() - size - 28)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)
        self._top_timer = QTimer(self)
        self._top_timer.timeout.connect(self._apply_topmost)
        self._top_timer.start(2500)
        QTimer.singleShot(80, self._apply_topmost)
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self._on_single_click)

    def set_presence(self, state: str, energy: float = 0.0) -> None:
        """可從任何線程呼叫。"""
        with self._lock:
            self._pending = (state or "idle", max(0.0, min(1.0, float(energy))))

    def _apply_topmost(self) -> None:
        if not self.isVisible():
            return
        try:
            if self._pinned:
                self.raise_()
            if os.name == "nt":
                import ctypes

                hwnd = int(self.winId())
                HWND_TOPMOST = -1
                HWND_NOTOPMOST = -2
                SWP_NOMOVE = 0x0002
                SWP_NOSIZE = 0x0001
                SWP_NOACTIVATE = 0x0010
                ctypes.windll.user32.SetWindowPos(
                    hwnd,
                    HWND_TOPMOST if self._pinned else HWND_NOTOPMOST,
                    0,
                    0,
                    0,
                    0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                )
        except Exception:
            pass

    def set_minimized(self, mini: bool) -> None:
        if bool(mini) == self._minimized:
            return
        geo = self.frameGeometry()
        br = geo.bottomRight()
        self._minimized = bool(mini)
        side = self._mini_size if self._minimized else self._full_size
        self.setFixedSize(side, side)
        self._size = side
        screen = QApplication.primaryScreen().availableGeometry()
        x = min(max(screen.left(), br.x() - side), screen.right() - side)
        y = min(max(screen.top(), br.y() - side), screen.bottom() - side)
        self.move(x, y)
        self.setToolTip(
            "Ada · 單擊開／關對話欄；雙擊還原"
            if self._minimized
            else "Ada · 單擊開／關對話欄；雙擊縮小；拖去移動；右鍵更多"
        )
        self._apply_topmost()
        self.update()
        self.minimized_changed.emit(self._minimized)

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        self.update()

    def _state_label(self, state: str | None = None) -> str:
        raw = STATE_LABELS.get(state or self._state, "待命中")
        if self._muted:
            return "靜音 · " + raw
        return raw

    def _context_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background:#071018; color:#d7eef8; border:1px solid #1a4a66; }"
            "QMenu::item:selected { background:#12324a; }"
        )
        if self._minimized:
            act = menu.addAction("還原光球")
            act.triggered.connect(lambda: self.set_minimized(False))
        else:
            act = menu.addAction("最小化")
            act.triggered.connect(lambda: self.set_minimized(True))
        pin = menu.addAction("置頂（唔俾其他視窗遮）")
        pin.setCheckable(True)
        pin.setChecked(self._pinned)

        def _toggle_pin(on: bool) -> None:
            self._pinned = on
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)
            self.show()
            self._apply_topmost()

        pin.toggled.connect(_toggle_pin)
        mute = menu.addAction("靜音（唔播讀）")
        mute.setCheckable(True)
        mute.setChecked(self._muted)

        def _toggle_mute(on: bool) -> None:
            from .voice_prefs import set_muted

            set_muted(on)
            self.set_muted(on)

        mute.toggled.connect(_toggle_mute)
        chat = menu.addAction("漂浮對話欄")
        chat.triggered.connect(self.toggled_chat.emit)
        menu.addSeparator()
        quit_act = menu.addAction("關閉 Ada 光球")
        quit_act.triggered.connect(self.close)
        menu.exec(pos)

    def _tick(self) -> None:
        with self._lock:
            self._state, self._energy = self._pending
        # 語音能量平滑，減少閃爍
        target = self._energy
        if self._state == "speaking":
            self._smooth_energy += (target - self._smooth_energy) * 0.35
        else:
            self._smooth_energy += (target - self._smooth_energy) * 0.12

        boost = {
            "idle": 0.028,
            "listening": 0.055,
            "thinking": 0.1,
            "speaking": 0.04 + 0.1 * self._smooth_energy,
        }.get(self._state, 0.028)
        self._phase += boost
        label = self._state_label()
        if label != self._shown_label:
            self._shown_label = label
            self._reveal = 0.0
        self._reveal = min(1.0, self._reveal + 0.055)
        for p in self._particles:
            spin = p["speed"] * (1.0 + 0.6 * self._smooth_energy)
            if self._state == "thinking":
                spin *= 1.8
            elif self._state == "speaking":
                spin *= 0.9 + 1.4 * self._smooth_energy
            p["angle"] = (p["angle"] + 0.02 * spin) % math.tau
        self.update()

    def paintEvent(self, _event) -> None:
        try:
            self._paint()
        except Exception:
            pass

    def _paint(self) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # 完全透明底，避免任何方形底色
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 0))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        cx = cy = self._size / 2
        # 光暈最外緣必須淡入透明，留邊距唔掂窗框
        max_r = self._size * 0.46
        breath = 0.5 + 0.5 * math.sin(self._phase)
        energy = self._smooth_energy
        state = self._state

        aura_r = 78 + 14 * breath + 36 * energy
        if state == "listening":
            aura_r += 8 + 10 * energy
        if state == "speaking":
            # 跟語音能量脹縮，唔再靠假正弦狂震
            aura_r += 6 + 42 * energy
        aura_r = min(aura_r, max_r)

        grad = QRadialGradient(cx, cy, aura_r)
        if state == "thinking":
            grad.setColorAt(0.0, QColor(120, 210, 255, 90))
            grad.setColorAt(0.45, QColor(40, 140, 255, 40))
            grad.setColorAt(0.85, QColor(0, 50, 90, 8))
            grad.setColorAt(1.0, QColor(0, 40, 80, 0))
        elif state == "speaking":
            a0 = 90 + int(50 * energy)
            grad.setColorAt(0.0, QColor(180, 240, 255, min(200, a0)))
            grad.setColorAt(0.35, QColor(60, 170, 255, 40 + int(35 * energy)))
            grad.setColorAt(0.8, QColor(20, 80, 140, 6))
            grad.setColorAt(1.0, QColor(0, 30, 70, 0))
        else:
            grad.setColorAt(0.0, QColor(100, 200, 255, 70 + int(40 * energy)))
            grad.setColorAt(0.5, QColor(30, 120, 220, 28))
            grad.setColorAt(0.88, QColor(0, 40, 80, 6))
            grad.setColorAt(1.0, QColor(0, 20, 50, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(int(cx - aura_r), int(cy - aura_r), int(aura_r * 2), int(aura_r * 2))

        ring_r = min(58 + 6 * breath + 22 * energy, max_r * 0.72)
        pen = QPen(QColor(140, 220, 255, 120 if state != "idle" else 55))
        pen.setWidthF(1.4 + 1.2 * energy)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(int(cx - ring_r), int(cy - ring_r), int(ring_r * 2), int(ring_r * 2))

        if state in {"listening", "speaking"}:
            for i in range(2):
                pulse = energy if state == "speaking" else abs(math.sin(self._phase + i))
                rr = min(ring_r + 10 + i * 12 + 14 * pulse, max_r * 0.9)
                alpha = int((45 - i * 15) * (0.45 + 0.55 * pulse))
                pen = QPen(QColor(100, 190, 255, max(8, alpha)))
                pen.setWidthF(1.0)
                painter.setPen(pen)
                painter.drawEllipse(int(cx - rr), int(cy - rr), int(rr * 2), int(rr * 2))

        for p in self._particles:
            wobble = 3 * math.sin(self._phase * 1.3 + p["angle"])
            r = min(p["radius"] + wobble + 14 * energy, max_r * 0.85)
            x = cx + math.cos(p["angle"]) * r
            y = cy + math.sin(p["angle"]) * r * 0.72
            s = p["size"] * (1.0 + 0.8 * energy)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(170, 230, 255, 100 + int(50 * energy)))
            painter.drawEllipse(int(x - s), int(y - s), int(s * 2), int(s * 2))

        core_r = 24 + 5 * breath + 14 * energy
        core = QRadialGradient(cx - 6, cy - 8, core_r)
        core.setColorAt(0.0, QColor(255, 255, 255, 230))
        core.setColorAt(0.25, QColor(180, 235, 255, 210))
        core.setColorAt(0.65, QColor(40, 150, 255, 160))
        core.setColorAt(1.0, QColor(10, 60, 140, 0))
        painter.setBrush(core)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(int(cx - core_r), int(cy - core_r), int(core_r * 2), int(core_r * 2))

        highlight = QRadialGradient(cx - 8, cy - 10, 12)
        highlight.setColorAt(0.0, QColor(255, 255, 255, 220))
        highlight.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setBrush(highlight)
        painter.drawEllipse(int(cx - 18), int(cy - 20), 24, 24)

        if not self._minimized:
            self._paint_label(painter, state, cx, cy, ring_r, energy, breath)
            self._paint_min_btn(painter)
        else:
            self._min_btn = QRect()

    def _paint_min_btn(self, painter: QPainter) -> None:
        s = 22
        cx = cy = self._size / 2
        # 貼近光環右上（約 2 點鐘），唔再黐透明畫布角落
        r = min(self._size * 0.21, 88)
        x = int(cx + r * 0.82 - s / 2)
        y = int(cy - r * 0.82 - s / 2)
        self._min_btn = QRect(x, y, s, s)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(4, 22, 40, 140))
        painter.drawEllipse(self._min_btn)
        pen = QPen(QColor(160, 220, 255, 190))
        pen.setWidthF(1.8)
        painter.setPen(pen)
        mid_y = y + s // 2
        painter.drawLine(x + 8, mid_y, x + s - 8, mid_y)

    def _paint_label(
        self,
        painter: QPainter,
        state: str,
        cx: float,
        cy: float,
        ring_r: float,
        energy: float,
        breath: float,
    ) -> None:
        raw = self._state_label(state)
        n = max(1, len(raw))
        shown = max(1, min(n, int(math.ceil(n * (self._reveal ** 0.7)))))
        label = raw[:shown]
        if self._reveal >= 0.98:
            if state == "thinking":
                label = raw + "." * (1 + int(self._phase * 2.4) % 3)
            elif state == "listening" and (0.5 + 0.5 * math.sin(self._phase * 3.2)) > 0.28:
                label = raw + " ▍"

        font = QFont()
        font.setFamilies(
            ["Microsoft JhengHei", "Microsoft YaHei", "PingFang HK", "Segoe UI"]
        )
        font.setPointSize(11)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.0)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        text_w = fm.horizontalAdvance(label)
        text_h = fm.height()
        bob = (1.6 + 0.6 * breath) * math.sin(self._phase * (1.5 if state == "idle" else 2.3))
        box_h = text_h + 8
        box_w = text_w + 34
        box_x = int(cx - box_w / 2)
        box_y = int(cy + ring_r + 6 + bob)

        pulse = 0.55 + 0.45 * math.sin(self._phase * (2.0 if state != "thinking" else 4.2))
        if state == "speaking":
            pulse = 0.4 + 0.6 * energy
        elif state == "listening":
            pulse = 0.5 + 0.5 * abs(math.sin(self._phase * 2.8))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(2, 16, 34, int(60 + 55 * pulse)))
        painter.drawRoundedRect(box_x, box_y, int(box_w), int(box_h), 8, 8)

        line_y = box_y + box_h - 3
        scan = ((self._phase * 0.28) % 1.0) if state == "thinking" else (0.5 + 0.5 * math.sin(self._phase * 1.7))
        pen = QPen(QColor(80, 180, 255, int(35 + 80 * pulse)))
        pen.setWidthF(1.0)
        painter.setPen(pen)
        painter.drawLine(box_x + 10, line_y, box_x + int(box_w) - 10, line_y)
        sweep_w = max(16, int(box_w * 0.3))
        sweep_x = box_x + 10 + int(max(0, box_w - 20 - sweep_w) * scan)
        glow = QPen(QColor(190, 245, 255, int(130 + 90 * pulse)))
        glow.setWidthF(1.7)
        painter.setPen(glow)
        painter.drawLine(sweep_x, line_y, sweep_x + sweep_w, line_y)

        br_a = int(100 + 120 * pulse)
        painter.setPen(QColor(150, 225, 255, br_a))
        painter.drawText(QRect(box_x, box_y, 16, box_h), Qt.AlignmentFlag.AlignCenter, "⟨")
        painter.drawText(
            QRect(box_x + int(box_w) - 16, box_y, 16, box_h),
            Qt.AlignmentFlag.AlignCenter,
            "⟩",
        )

        x = cx - text_w / 2
        baseline = box_y + (box_h + fm.ascent() - fm.descent()) / 2
        for i, ch in enumerate(label):
            wobble = 0.8 * math.sin(self._phase * 2.0 + i * 0.5)
            flicker = 0.8 + 0.2 * math.sin(self._phase * 2.8 + i * 0.85)
            if state == "thinking":
                flicker = 0.58 + 0.42 * abs(math.sin(self._phase * 5.5 + i * 1.2))
            a = int(165 * flicker * (0.55 + 0.45 * pulse) + 70)
            gx = int(x)
            gy = int(baseline + wobble)
            painter.setPen(QColor(70, 180, 255, int(min(180, a * 0.4))))
            painter.drawText(gx - 1, gy, ch)
            painter.drawText(gx + 1, gy, ch)
            painter.setPen(QColor(220, 248, 255, min(255, a)))
            painter.drawText(gx, gy, ch)
            x += fm.horizontalAdvance(ch)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self._context_menu(event.globalPosition().toPoint())
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        if (not self._minimized) and self._min_btn.contains(pos):
            self._click_timer.stop()
            self._click_armed = False
            self.set_minimized(True)
            return
        gp = event.globalPosition().toPoint()
        self._click_armed = True
        self._press_global = gp
        self._dragging = False
        self._drag_origin = gp - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_origin is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        gp = event.globalPosition().toPoint()
        if not self._dragging and self._press_global is not None:
            thresh = max(8, QApplication.startDragDistance())
            if (gp - self._press_global).manhattanLength() >= thresh:
                self._dragging = True
                self._click_timer.stop()
        if self._dragging:
            self.move(gp - self._drag_origin)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        dragged = self._dragging
        armed = self._click_armed
        swallow = self._swallow_click
        self._drag_origin = None
        self._press_global = None
        self._dragging = False
        self._click_armed = False
        self._swallow_click = False
        if dragged or not armed or swallow:
            return
        self._click_timer.start(QApplication.doubleClickInterval())

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._click_timer.stop()
        self._swallow_click = True
        self._click_armed = False
        self.set_minimized(not self._minimized)

    def _on_single_click(self) -> None:
        self.toggled_chat.emit()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self.moved.emit()

    def closeEvent(self, event) -> None:
        self.closed.emit()
        super().closeEvent(event)


def run_orb_app(on_ready: Callable[[OrbWidget, QApplication], None]) -> int:
    import sys

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(True)
    orb = OrbWidget()
    orb.show()
    on_ready(orb, app)
    return app.exec()
