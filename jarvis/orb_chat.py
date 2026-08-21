"""光球旁漂浮對話欄：輸入 + 近期聊天；可睇圖譜 tab。"""

from __future__ import annotations

import re

from PyQt6.QtCore import QPoint, Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices, QFont, QKeyEvent, QTextCursor
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSizeGrip,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

STYLE = """
QWidget#AdaChatDock {
  background: rgba(6, 12, 20, 230);
  border: 1px solid rgba(79, 210, 255, 70);
  border-radius: 12px;
}
QLabel#AdaChatTitle { color: #9be7ff; letter-spacing: 0.12em; font-size: 11px; }
QTextBrowser, QTextEdit, QPlainTextEdit {
  background: rgba(8, 16, 28, 200);
  color: #d7eef8;
  border: 1px solid rgba(79, 210, 255, 40);
  border-radius: 8px;
  font-size: 12px;
}
QPushButton {
  background: rgba(79, 210, 255, 28);
  color: #9be7ff;
  border: 1px solid rgba(79, 210, 255, 80);
  border-radius: 8px;
  padding: 6px 10px;
}
QPushButton:hover { background: rgba(79, 210, 255, 48); }
QPushButton#AdaMuteBtn[muted="1"] {
  color: #c45a6a;
  border-color: rgba(196, 90, 106, 140);
  background: rgba(196, 90, 106, 36);
}
QPushButton#AdaMenuBtn {
  min-width: 28px;
  max-width: 36px;
  padding: 4px 8px;
  font-size: 15px;
  font-weight: 700;
  letter-spacing: 0;
}
QSizeGrip { width: 14px; height: 14px; }
"""

DOC_CSS = """
body { color: #d7eef8; font-size: 12px; }
h1, h2, h3 { color: #9be7ff; font-size: 13px; margin: 8px 0 4px; }
p { margin: 0 0 8px; }
ul, ol { margin: 4px 0 8px; padding-left: 18px; }
li { margin: 2px 0; }
b, strong { color: #e8f7ff; }
code { font-family: Consolas, 'Cascadia Mono', monospace; font-size: 11px;
  background: #0d2233; padding: 1px 4px; }
pre { background: #071018; border: 1px solid #1a4a66; padding: 8px; }
table { border-collapse: collapse; font-size: 11px; }
th, td { border: 1px solid #2a5a78; padding: 4px 7px; }
th { background: #12324a; color: #9be7ff; }
a { color: #4fd2ff; }
.hint { color: #6d8494; }
.meta { color: #6d8494; font-size: 11px; }
.k { color: #7ecbff; margin-right: 6px; }
.ttl { color: #d7eef8; }
.on { color: #6dffb0; }
.off { color: #c45a6a; }
"""

TABS = (
    ("chat", "對話"),
    ("trace", "過程"),
    ("auto", "自動化"),
    ("brief", "總結"),
    ("mem", "記憶"),
    ("conn", "連線"),
)
EDGE_MARGIN = 8


def _esc(s: str) -> str:
    return (
        (s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _inline_md(s: str) -> str:
    t = _esc(s)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(^|[^*])\*([^*]+)\*", r"\1<i>\2</i>", t)
    t = re.sub(
        r"\[([^\]]+)\]\((https?:[^)]+)\)",
        r'<a href="\2">\1</a>',
        t,
    )
    return t


def _md_table(block: str) -> str:
    rows = [r.strip() for r in block.split("\n") if "|" in r.strip()]
    if len(rows) < 2:
        return f"<p>{_inline_md(block)}</p>"

    def cells(row: str) -> list[str]:
        return [c.strip() for c in re.sub(r"^\||\|$", "", row).split("|")]

    sep_re = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?$")
    head = cells(rows[0])
    body = [r for r in rows[1:] if not sep_re.match(r)]
    thead = "<tr>" + "".join(f"<th>{_inline_md(c)}</th>" for c in head) + "</tr>"
    tbody = "".join(
        "<tr>" + "".join(f"<td>{_inline_md(c)}</td>" for c in cells(r)) + "</tr>"
        for r in body
    )
    return f"<table>{thead}{tbody}</table>"


def md_to_html(src: str) -> str:
    raw = (src or "").replace("\r\n", "\n").strip()
    if not raw:
        return ""
    fences: list[str] = []

    def _keep_fence(m: re.Match) -> str:
        fences.append(f"<pre><code>{_esc(m.group(1).rstrip(chr(10)))}</code></pre>")
        return f"\n%%FENCE{len(fences) - 1}%%\n"

    text = re.sub(r"```[\w]*\n(.*?)```", _keep_fence, raw, flags=re.S)
    bits = []
    for block in re.split(r"\n{2,}", text):
        t = block.strip()
        if not t:
            continue
        fm = re.match(r"^%%FENCE(\d+)%%$", t)
        if fm:
            idx = int(fm.group(1))
            bits.append(fences[idx] if 0 <= idx < len(fences) else "")
            continue
        lines = [ln for ln in t.split("\n") if ln.strip()]
        if lines and all("|" in ln for ln in lines):
            bits.append(_md_table(t))
            continue
        if re.search(r"^#{1,3}\s", t, re.M):
            chunk = []
            for line in t.split("\n"):
                m = re.match(r"^(#{1,3})\s+(.*)$", line)
                if not m:
                    chunk.append(f"<p>{_inline_md(line)}</p>")
                else:
                    n = len(m.group(1))
                    chunk.append(f"<h{n}>{_inline_md(m.group(2))}</h{n}>")
            bits.append("".join(chunk))
            continue
        if lines and all(re.match(r"^[-*]\s", ln.strip()) for ln in lines):
            items = "".join(
                f"<li>{_inline_md(re.sub(r'^[-*]\s+', '', ln.strip()))}</li>"
                for ln in lines
            )
            bits.append(f"<ul>{items}</ul>")
            continue
        if lines and all(re.match(r"^\d+\.\s", ln.strip()) for ln in lines):
            items = "".join(
                f"<li>{_inline_md(re.sub(r'^\d+\.\s+', '', ln.strip()))}</li>"
                for ln in lines
            )
            bits.append(f"<ol>{items}</ol>")
            continue
        bits.append(f"<p>{_inline_md(t).replace(chr(10), '<br>')}</p>")
    return "".join(bits) or f"<p>{_esc(raw)}</p>"


class _AskBox(QPlainTextEdit):
    def __init__(self, on_send, parent=None):
        super().__init__(parent)
        self._on_send = on_send
        self.setPlaceholderText("問 Ada · Enter 發送 · Shift+Enter 換行")
        self.setFixedHeight(64)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            event.accept()
            self._on_send()
            return
        super().keyPressEvent(event)


class ChatDock(QWidget):
    def __init__(self, orb: QWidget | None = None):
        super().__init__()
        self._orb = orb
        self._last_sig = ""
        self._pending: list[str] = []
        self._jump_latest = True
        self._tab = "chat"
        self.setObjectName("AdaChatDock")
        self.setWindowTitle("Ada 對話")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setStyleSheet(STYLE)
        self.setMinimumSize(280, 260)
        self.resize(360, 440)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)
        top = QHBoxLayout()
        self.title = QLabel("A.D.A.  ·  對話")
        self.title.setObjectName("AdaChatTitle")
        top.addWidget(self.title, 1)
        self.mute_btn = QPushButton("播讀")
        self.mute_btn.setObjectName("AdaMuteBtn")
        self.mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mute_btn.clicked.connect(self._toggle_mute)
        top.addWidget(self.mute_btn)
        self.menu_btn = QPushButton("三")
        self.menu_btn.setObjectName("AdaMenuBtn")
        self.menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.menu_btn.setToolTip("切換分頁：過程、自動化、總結…")
        self.menu_btn.clicked.connect(self._open_tabs)
        top.addWidget(self.menu_btn)
        root.addLayout(top)

        self.log = QTextBrowser()
        self.log.setReadOnly(True)
        self.log.setOpenLinks(False)
        self.log.setOpenExternalLinks(False)
        self.log.setFrameShape(QFrame.Shape.NoFrame)
        self.log.document().setDefaultStyleSheet(DOC_CSS)
        self.log.anchorClicked.connect(self._on_link)
        font = QFont()
        font.setPointSize(10)
        self.log.setFont(font)
        root.addWidget(self.log, 1)

        self.ask = _AskBox(self._send, self)
        root.addWidget(self.ask)

        send_row = QHBoxLayout()
        send = QPushButton("發送")
        send.clicked.connect(self._send)
        send_row.addWidget(send, 1)
        grip = QSizeGrip(self)
        grip.setFixedSize(14, 14)
        send_row.addWidget(grip, 0, Qt.AlignmentFlag.AlignBottom)
        root.addLayout(send_row)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(900)
        QTimer.singleShot(80, self._refresh)
        try:
            from .voice_prefs import is_muted, register_listener

            register_listener(self._on_mute_pref)
            self._sync_mute(is_muted())
        except Exception:
            self._sync_mute(False)

    def bind_orb(self, orb: QWidget) -> None:
        self._orb = orb

    def toggle(self) -> None:
        if self.isVisible():
            self.hide()
            return
        self._place()
        self.show()
        self.raise_()
        self.ask.setFocus()
        self._last_sig = ""
        self._jump_latest = True
        self._refresh()
        try:
            from .voice_prefs import is_muted

            self._sync_mute(is_muted())
        except Exception:
            pass

    def _set_tab(self, tab: str) -> None:
        names = dict(TABS)
        if tab not in names:
            tab = "chat"
        self._tab = tab
        self.title.setText(f"A.D.A.  ·  {names[tab]}")
        self._last_sig = ""
        self._jump_latest = True
        self._refresh()

    def _open_tabs(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background:#071018; color:#d7eef8; border:1px solid #1a4a66; }"
            "QMenu::item:selected { background:#12324a; }"
        )
        for key, label in TABS:
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(self._tab == key)
            act.triggered.connect(lambda _=False, k=key: self._set_tab(k))
        pos = self.menu_btn.mapToGlobal(QPoint(0, self.menu_btn.height()))
        menu.exec(pos)

    def _toggle_mute(self) -> None:
        from .voice_prefs import is_muted, set_muted

        set_muted(not is_muted())

    def _on_mute_pref(self, on: bool) -> None:
        QTimer.singleShot(0, lambda: self._sync_mute(on))

    def _sync_mute(self, on: bool) -> None:
        muted = bool(on)
        self.mute_btn.setText("靜音" if muted else "播讀")
        self.mute_btn.setToolTip(
            "而家靜音（唔播讀）。撳返開播讀。" if muted else "撳呢度即時靜音，唔等呢句讀完。"
        )
        self.mute_btn.setProperty("muted", "1" if muted else "0")
        self.mute_btn.style().unpolish(self.mute_btn)
        self.mute_btn.style().polish(self.mute_btn)

    def follow(self) -> None:
        if self.isVisible():
            self._place()

    def _place(self) -> None:
        screen = QApplication.primaryScreen().availableGeometry()
        w, h = self.width(), self.height()
        if self._orb is not None:
            og = self._orb.frameGeometry()
            x = og.left() - w - 10
            if x < screen.left():
                x = min(og.right() + 10, screen.right() - w)
            y = max(screen.top(), min(og.bottom() - h, screen.bottom() - h))
        else:
            x = screen.right() - w - 24
            y = screen.bottom() - h - 24
        self.move(x, y)

    def _edges_at(self, pos) -> Qt.Edge:
        m = EDGE_MARGIN
        r = self.rect()
        edges = Qt.Edge(0)
        if pos.x() <= m:
            edges |= Qt.Edge.LeftEdge
        if pos.x() >= r.width() - m:
            edges |= Qt.Edge.RightEdge
        if pos.y() <= m:
            edges |= Qt.Edge.TopEdge
        if pos.y() >= r.height() - m:
            edges |= Qt.Edge.BottomEdge
        return edges

    def _cursor_for(self, edges: Qt.Edge):
        left = bool(edges & Qt.Edge.LeftEdge)
        right = bool(edges & Qt.Edge.RightEdge)
        top = bool(edges & Qt.Edge.TopEdge)
        bottom = bool(edges & Qt.Edge.BottomEdge)
        if (left and top) or (right and bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if (right and top) or (left and bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if left or right:
            return Qt.CursorShape.SizeHorCursor
        if top or bottom:
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            edges = self._edges_at(event.position().toPoint())
            handle = self.windowHandle()
            if edges and handle is not None:
                handle.startSystemResize(edges)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self.setCursor(self._cursor_for(self._edges_at(event.position().toPoint())))
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self.unsetCursor()
        super().leaveEvent(event)

    def _send(self) -> None:
        q = self.ask.toPlainText().strip()
        if not q:
            return
        self.ask.clear()
        try:
            from .graph_bridge import enqueue_text

            enqueue_text(q)
        except Exception as exc:
            self.log.append(f"<span style='color:#c45a6a'>發送失敗：{exc}</span>")
            return
        self._pending.append(q)
        self._last_sig = ""
        self._jump_latest = True
        if self._tab != "chat":
            self._set_tab("chat")
        else:
            self._refresh()

    def _on_link(self, url: QUrl) -> None:
        s = url.toString()
        if s.startswith("http://") or s.startswith("https://"):
            QDesktopServices.openUrl(url)
            return
        if s.startswith("ada://auto/toggle/"):
            jid = s.rsplit("/", 1)[-1]
            try:
                from .automations import act

                act("toggle", jid)
            except Exception:
                pass
            self._last_sig = ""
            self._refresh()

    def _refresh(self) -> None:
        if not self.isVisible():
            return
        html, sig, stick_bottom = self._content()
        jump = self._jump_latest
        if sig == self._last_sig:
            if jump:
                self._jump_latest = False
                if stick_bottom:
                    self._scroll_latest()
            return
        self._last_sig = sig
        bar = self.log.verticalScrollBar()
        stick = jump or (stick_bottom and bar.value() >= bar.maximum() - 24)
        self.log.setHtml(html)
        if stick:
            self._jump_latest = False
            self._scroll_latest()

    def _content(self) -> tuple[str, str, bool]:
        tab = self._tab
        try:
            if tab == "trace":
                return self._trace_html()
            if tab == "auto":
                return self._auto_html()
            if tab == "brief":
                return self._brief_html()
            if tab == "mem":
                return self._mem_html()
            if tab == "conn":
                return self._conn_html()
            return self._chat_html()
        except Exception as exc:
            return (
                f"<span class='hint'>讀取失敗：{_esc(str(exc))}</span>",
                f"err:{tab}:{exc}",
                False,
            )

    def _chat_html(self) -> tuple[str, str, bool]:
        from .chat_log import recent
        from .graph_bridge import poll_stream

        items = recent(limit=40)
        live = poll_stream() or {}
        logged_user = {
            (it.get("text") or "").strip()
            for it in items
            if it.get("role") == "user"
        }
        self._pending = [p for p in self._pending if p not in logged_user]
        extra = "".join(
            f"<div style='margin:0 0 8px'><b style='color:#4fd2ff'>你</b> "
            f"<span class='meta'>發送中</span><br>{_esc(p)}</div>"
            for p in self._pending
        )
        sig = (
            f"chat:{len(items)}:{items[-1].get('text','')[:40] if items else ''}:"
            f"{live.get('seq')}:{live.get('done')}:{len(self._pending)}"
        )
        bits = []
        for it in items:
            who = it.get("label") or ("你" if it.get("role") == "user" else "Ada")
            color = "#4fd2ff" if it.get("role") == "user" else "#7ecbff"
            when = it.get("time") or ""
            raw = (it.get("text") or "").strip()
            if it.get("role") == "user":
                body = _esc(raw)[:1200]
            else:
                body = md_to_html(raw[:12000])
            bits.append(
                f"<div style='margin:0 0 8px'><b style='color:{color}'>{_esc(str(who))}</b> "
                f"<span class='meta'>{_esc(str(when))}</span><br>{body}</div>"
            )
        if live and not live.get("done") and live.get("body"):
            bits.append(
                f"<div style='margin:0 0 8px'><b style='color:#7ecbff'>Ada</b> "
                f"<span class='meta'>輸出中</span><br>"
                f"{md_to_html(str(live.get('body') or '')[:8000])}</div>"
            )
        html = "".join(bits) + extra or (
            "<span class='hint'>未有對話。喺下面輸入，或語音叫 Ada。</span>"
        )
        return html, sig, True

    def _trace_html(self) -> tuple[str, str, bool]:
        from .trace import snapshot

        data = snapshot(since=0)
        items = data.get("items") or []
        now = data.get("current") or "待命"
        sig = f"trace:{data.get('seq')}:{now}:{len(items)}"
        bits = [f"<p><b>狀態</b> · {_esc(str(now))}</p>"]
        if not items:
            bits.append("<p class='hint'>未有過程紀錄。Ada 處理任務時會出現思考／讀檔／改檔。</p>")
        for it in items[-80:]:
            n = int(it.get("count") or 1)
            count = f" ×{n}" if n > 1 else ""
            clock = _esc(str(it.get("clock") or ""))
            bits.append(
                f"<div style='margin:0 0 6px'><span class='meta'>{clock}</span> "
                f"<span class='k'>{_esc(str(it.get('label') or it.get('kind') or ''))}</span>"
                f"<span class='ttl'>{_esc(str(it.get('title') or ''))}{count}</span>"
                + (
                    f"<div class='meta'>{_esc(str(it.get('detail')))}</div>"
                    if it.get("detail")
                    else ""
                )
                + "</div>"
            )
        return "".join(bits), sig, True

    def _auto_html(self) -> tuple[str, str, bool]:
        from .automations import snapshot

        data = snapshot()
        jobs = data.get("jobs") or []
        skills = data.get("skills") or []
        n = data.get("norton") or {}
        sig = f"auto:{len(jobs)}:{len(skills)}:{n.get('connected')}:{n.get('detail','')[:20]}"
        bits = [
            "<p><b>Norton</b> · "
            + ("已連" if n.get("connected") else ("已裝" if n.get("installed") else "未連"))
            + f"<br><span class='meta'>{_esc(str(n.get('detail') or ''))}</span></p>",
            "<p><b>內建／自訂任務</b></p>",
        ]
        if not jobs:
            bits.append("<p class='hint'>未有自動化。</p>")
        for j in jobs:
            on = bool(j.get("enabled"))
            jid = _esc(str(j.get("id") or ""))
            state = "開" if on else "關"
            cls = "on" if on else "off"
            bits.append(
                f"<div style='margin:0 0 8px'><b>{_esc(str(j.get('name') or j.get('id')))}</b> "
                f"<span class='{cls}'>{state}</span><br>"
                f"<span class='meta'>{_esc(str(j.get('detail') or j.get('message') or ''))}</span><br>"
                f"<a href='ada://auto/toggle/{jid}'>{'關閉' if on else '開啓'}</a></div>"
            )
        bits.append("<p><b>待批准技能</b></p>")
        if not skills:
            bits.append("<p class='hint'>未有待批准技能。完整操作去圖譜 UI 自動化 tab。</p>")
        for s in skills[:12]:
            bits.append(
                f"<div style='margin:0 0 8px'><b>{_esc(str(s.get('name') or ''))}</b> "
                f"<span class='meta'>{_esc(str(s.get('status') or 'pending'))}</span><br>"
                f"<span class='meta'>{_esc(str(s.get('purpose') or ''))}</span></div>"
            )
        return "".join(bits), sig, False

    def _brief_html(self) -> tuple[str, str, bool]:
        from .graph_bridge import poll_brief

        b = poll_brief() or {}
        if not b.get("seq"):
            return (
                "<p class='hint'>未有總結。深度分析會出現喺呢度。</p>",
                "brief:0",
                False,
            )
        sig = f"brief:{b.get('seq')}"
        title = _esc(str(b.get("title") or "總結"))
        q = _esc(str(b.get("user") or ""))
        body = md_to_html(str(b.get("body") or ""))
        links = "".join(
            f"<div><a href='{_esc(str(l.get('url')))}'>"
            f"{_esc(str(l.get('title') or l.get('url')))}</a></div>"
            for l in (b.get("links") or [])
            if isinstance(l, dict) and l.get("url")
        )
        html = f"<p><b>{title}</b></p>"
        if q:
            html += f"<p class='meta'>問：{q}</p>"
        html += body + (f"<p><b>連結</b></p>{links}" if links else "")
        return html, sig, False

    def _mem_html(self) -> tuple[str, str, bool]:
        from .memory import snapshot

        data = snapshot()
        facts = data.get("facts") or []
        paths = data.get("paths") or []
        sig = f"mem:{len(facts)}:{len(paths)}"
        bits = ["<p><b>冷記憶</b></p>"]
        if not facts:
            bits.append("<p class='hint'>未有冷記憶。</p>")
        for f in facts[-40:]:
            bits.append(f"<div style='margin:0 0 6px'>· {_esc(str(f))}</div>")
        bits.append("<p><b>路徑記憶</b></p>")
        if not paths:
            bits.append("<p class='hint'>未有路徑記憶。</p>")
        for p in paths[-20:]:
            if isinstance(p, dict):
                line = _esc(str(p.get("path") or ""))
                if p.get("note"):
                    line += f"<br><span class='meta'>{_esc(str(p.get('note')))}</span>"
                bits.append(f"<div style='margin:0 0 6px'>{line}</div>")
        return "".join(bits), sig, False

    def _conn_html(self) -> tuple[str, str, bool]:
        from .connections import snapshot

        data = snapshot()
        svcs = data.get("services") or data.get("items") or []
        if isinstance(data, dict) and not svcs:
            svcs = [
                s
                for s in data.values()
                if isinstance(s, dict) and s.get("name")
            ]
        sig = f"conn:{len(svcs)}:{str(data)[:80]}"
        bits = ["<p><b>已鏈接服務</b></p>"]
        if not svcs:
            bits.append("<p class='hint'>未有連線資料。完整操作去圖譜 UI。</p>")
        for s in svcs:
            if not isinstance(s, dict):
                continue
            on = bool(s.get("connected"))
            cls = "on" if on else "off"
            bits.append(
                f"<div style='margin:0 0 8px'><b>{_esc(str(s.get('name') or s.get('id')))}</b> "
                f"<span class='{cls}'>{'已連' if on else '未連'}</span> "
                f"<span class='meta'>{_esc(str(s.get('kind') or ''))}</span><br>"
                f"<span class='meta'>{_esc(str(s.get('detail') or ''))}</span></div>"
            )
        return "".join(bits), sig, False

    def _scroll_latest(self) -> None:
        bar = self.log.verticalScrollBar()
        self.log.moveCursor(QTextCursor.MoveOperation.End)
        bar.setValue(bar.maximum())
        QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))
        QTimer.singleShot(80, lambda: bar.setValue(bar.maximum()))
