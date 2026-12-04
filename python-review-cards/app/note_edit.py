"""Typora-inspired Markdown notes: shortcuts, toolbar, slash menu, live preview."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QFont,
    QImage,
    QKeySequence,
    QPixmap,
    QShortcut,
    QTextCursor,
    QTextDocument,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .runtime_env import runtime_dir

try:
    import markdown as md_lib
except ImportError:  # pragma: no cover
    md_lib = None

NOTES_IMAGE_DIR = "notes-images"
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
_MAX_SAVE_EDGE = 2560
_MD_EXTENSIONS = [
    "extra",
    "nl2br",
    "sane_lists",
    "toc",
    "admonition",
]
_ZOOM_MIN = 0.4
_ZOOM_MAX = 3.0
_ZOOM_STEP = 0.1

_MD_IMG_RE = re.compile(
    r"!\[([^\]]*)\]\(([^)]+)\)(?:\{:([^}]*)\})?",
)
_HTML_IMG_SRC_RE = re.compile(
    r'(<img\b[^>]*\bsrc=["\'])([^"\']+)(["\'])',
    re.IGNORECASE,
)
_TASK_ITEM_RE = re.compile(
    r"(?m)^(\s*)([-*+])\s+\[([ xX])\]\s+(.*)$",
)
_HIGHLIGHT_RE = re.compile(r"==([^=\n]+)==")
_LIST_LINE_RE = re.compile(
    r"^(\s*)("
    r"[-*+]\s+(?:\[[ xX]\]\s+)?"
    r"|\d+[.)]\s+"
    r"|>+\s*"
    r")(.*)$"
)
# Fenced code blocks (``` or ~~~), kept intact during tolerant preprocess
_FENCE_BLOCK_RE = re.compile(
    r"(^|\n)([`~]{3,})[^\n]*\n(?:[\s\S]*?\n)?\2[ \t]*(?=\n|$)",
    re.MULTILINE,
)
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_BLOCK_START_RE = re.compile(
    r"^\s*(?:"
    r"#{1,6}\s|"
    r">|"
    r"[-*+]\s|"
    r"\d+[.)]\s|"
    r"\||"
    r"[-*_]{3,}\s*$|"
    r"\[\s*toc\s*\]"
    r")",
    re.IGNORECASE,
)

# Typora-like / slash inserts: (label, insert_text, cursor_back)
_SLASH_ITEMS: list[tuple[str, str, int]] = [
    ("标题 1", "# ", 0),
    ("标题 2", "## ", 0),
    ("标题 3", "### ", 0),
    ("标题 4", "#### ", 0),
    ("段落", "", 0),
    ("无序列表", "- ", 0),
    ("有序列表", "1. ", 0),
    ("任务列表", "- [ ] ", 0),
    ("引用", "> ", 0),
    ("代码块", "```python\n\n```", 4),
    ("数学公式", "$$\n\n$$", 3),
    ("表格", "| 列1 | 列2 | 列3 |\n| --- | --- | --- |\n|  |  |  |\n", 0),
    ("分隔线", "\n---\n", 0),
    ("链接", "[链接文字](https://)", 1),
    ("图片", "![说明](路径)", 1),
    ("目录 [toc]", "[toc]\n", 0),
    ("高亮", "==高亮文字==", 6),
    ("删除线", "~~删除线~~", 5),
]


def _safe_card_id(card_id: str) -> str:
    return re.sub(r"[^\w.-]+", "_", card_id) or "card"


def notes_images_root() -> Path:
    return runtime_dir() / NOTES_IMAGE_DIR


def card_image_dir(card_id: str) -> Path:
    return notes_images_root() / _safe_card_id(card_id)


def runtime_base_url() -> QUrl:
    root = runtime_dir().resolve()
    url = QUrl.fromLocalFile(str(root))
    if not url.path().endswith("/"):
        url.setPath(url.path() + "/")
    return url


def note_is_html(text: str) -> bool:
    t = (text or "").lstrip().lower()
    return t.startswith("<!doctype") or t.startswith("<html")


def relativize_image_src(src: str) -> str:
    raw = (src or "").replace("&amp;", "&").strip()
    local = QUrl(raw).toLocalFile() if raw.lower().startswith("file:") else raw
    if not local:
        return raw.replace("\\", "/")
    path = Path(local)
    try:
        rel = path.resolve().relative_to(runtime_dir().resolve())
    except (ValueError, OSError):
        return Path(local).as_posix()
    return rel.as_posix()


def html_note_to_markdown(html: str) -> str:
    """Convert previously saved Qt HTML notes into Markdown."""
    doc = QTextDocument()
    doc.setHtml(html)
    lines: list[str] = []
    block = doc.begin()
    while block.isValid():
        pieces: list[str] = []
        iterator = block.begin()
        while not iterator.atEnd():
            frag = iterator.fragment()
            if frag.isValid():
                fmt = frag.charFormat()
                if fmt.isImageFormat():
                    img = fmt.toImageFormat()
                    src = relativize_image_src(img.name())
                    width = int(img.width()) if img.width() > 0 else 0
                    if width:
                        pieces.append(f'![]({src}){{: width="{width}"}}')
                    else:
                        pieces.append(f"![]({src})")
                else:
                    pieces.append(frag.text().replace("\ufffc", ""))
            iterator += 1
        lines.append("".join(pieces).rstrip())
        block = block.next()
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def serialize_note(edit: NoteEdit) -> str:
    return edit.to_markdown()


def _coerce_image(data: object) -> QImage | None:
    if data is None:
        return None
    if isinstance(data, QImage):
        return None if data.isNull() else data
    if isinstance(data, QPixmap):
        image = data.toImage()
        return None if image.isNull() else image
    try:
        image = QImage(data)
    except (TypeError, ValueError):
        return None
    return None if image.isNull() else image


def _image_from_url(url: QUrl) -> QImage | None:
    local = url.toLocalFile()
    if not local:
        return None
    path = Path(local)
    if path.suffix.lower() not in _IMAGE_SUFFIXES or not path.is_file():
        return None
    image = QImage(str(path))
    return None if image.isNull() else image


def _url_is_image(url: QUrl) -> bool:
    local = url.toLocalFile()
    if not local:
        return False
    return Path(local).suffix.lower() in _IMAGE_SUFFIXES


def _maybe_downscale_for_disk(image: QImage) -> QImage:
    w, h = image.width(), image.height()
    edge = max(w, h)
    if edge <= _MAX_SAVE_EDGE:
        return image
    scale = _MAX_SAVE_EDGE / float(edge)
    return image.scaled(
        max(1, int(w * scale)),
        max(1, int(h * scale)),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def _abs_file_url(src: str) -> str:
    raw = (src or "").strip().strip('"').strip("'")
    path = Path(raw)
    if not path.is_absolute():
        path = runtime_dir() / raw
    if path.exists():
        return QUrl.fromLocalFile(str(path.resolve())).toString()
    return raw


def prepare_markdown_for_preview(md: str) -> str:
    def md_img(match: re.Match[str]) -> str:
        alt, src, attrs = match.group(1), match.group(2), match.group(3)
        url = _abs_file_url(src)
        if attrs:
            return f"![{alt}]({url}){{:{attrs}}}"
        return f"![{alt}]({url})"

    text = _MD_IMG_RE.sub(md_img, md)

    def html_src(match: re.Match[str]) -> str:
        return f"{match.group(1)}{_abs_file_url(match.group(2))}{match.group(3)}"

    return _HTML_IMG_SRC_RE.sub(html_src, text)


def _gfm_task_lists(md: str) -> str:
    def repl(match: re.Match[str]) -> str:
        indent, _bullet, mark, body = match.groups()
        checked = mark.lower() == "x"
        box = "☑" if checked else "☐"
        return f"{indent}- {box} {body}"

    return _TASK_ITEM_RE.sub(repl, md)


def _protect_fenced_blocks(text: str) -> tuple[str, list[str]]:
    """Replace fenced code blocks with placeholders; return (text, blocks)."""
    blocks: list[str] = []

    def stash(match: re.Match[str]) -> str:
        blocks.append(match.group(0))
        return f"\0FENCE{len(blocks) - 1}\0"

    return _FENCE_BLOCK_RE.sub(stash, text), blocks


def _restore_fenced_blocks(text: str, blocks: list[str]) -> str:
    out = text
    for i, block in enumerate(blocks):
        out = out.replace(f"\0FENCE{i}\0", block)
    return out


def _fix_emphasis_spacing(text: str) -> str:
    """Typora-like: allow spaces inside **bold** / __bold__ / ~~strike~~ markers."""

    def squeeze(pattern: str, repl_open: str, repl_close: str, src: str) -> str:
        # **  body  **  /  **body **  /  ** body**
        return re.sub(
            pattern,
            lambda m: f"{repl_open}{m.group(1).strip()}{repl_close}",
            src,
        )

    text = squeeze(r"\*\*\s*([^*]+?)\s*\*\*", "**", "**", text)
    text = squeeze(r"__\s*([^_]+?)\s*__", "__", "__", text)
    text = squeeze(r"~~\s*([^~]+?)\s*~~", "~~", "~~", text)
    return text


def _close_unbalanced_inline_code(text: str) -> str:
    """Close odd backticks at EOL so they don't pair across soft-wrapped lines."""
    lines = text.split("\n")
    out: list[str] = []
    for line in lines:
        # Count unescaped single ` runs of length 1 (ignore ``` already fenced out)
        ticks = 0
        i = 0
        while i < len(line):
            if line[i] == "`":
                j = i
                while j < len(line) and line[j] == "`":
                    j += 1
                run = j - i
                if run == 1:
                    ticks += 1
                i = j
            else:
                i += 1
        if ticks % 2 == 1:
            line = line + "`"
        out.append(line)
    return "\n".join(out)


def _soft_join_two(left: str, right: str) -> str:
    """Join two soft-wrapped prose lines with Typora-ish spacing."""
    if left.endswith("  "):
        return left.rstrip() + "<br>\n" + right
    if not left:
        return right
    if not right:
        return left + "\n"
    a, b = left[-1], right[0]
    if _CJK_CHAR_RE.match(a) and (_CJK_CHAR_RE.match(b) or b.isalnum()):
        return left + right
    if (a.isalnum() or a in ".,;:)]}》」』") and _CJK_CHAR_RE.match(b):
        return left + right
    return left + " " + right.lstrip()


def _join_soft_breaks(text: str) -> str:
    """Join single newlines inside prose paragraphs (Typora continuous wrap).

    Blank lines still split paragraphs. Lists / quotes / tables / headings stay
    on their own lines. CJK abutting joins with no space; else a space.
    Two trailing spaces (CommonMark hard break) become an explicit <br>.
    """
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if not line.strip() or _BLOCK_START_RE.match(line) or "\0FENCE" in line:
            out.append(line)
            i += 1
            continue
        merged = line
        i += 1
        while i < n:
            nxt = lines[i]
            if not nxt.strip() or _BLOCK_START_RE.match(nxt) or "\0FENCE" in nxt:
                break
            merged = _soft_join_two(merged, nxt)
            i += 1
        out.append(merged)
    return "\n".join(out)

def tolerant_markdown_source(md: str) -> str:
    """Make imperfect Markdown preview like Typora: keep full text visible.

    - Soft-wrapped prose lines join into continuous paragraphs
    - ``**foo **`` / ``** foo**`` still bold
    - Unclosed inline `` ` `` closed at EOL so following Chinese is not eaten
    """
    text = (md or "").replace("\r\n", "\n").replace("\r", "\n")
    text, fences = _protect_fenced_blocks(text)
    text = _close_unbalanced_inline_code(text)
    text = _join_soft_breaks(text)
    text = _fix_emphasis_spacing(text)
    return _restore_fenced_blocks(text, fences)


def render_note_markdown(md: str, *, zoom: float = 1.0) -> str:
    source = prepare_markdown_for_preview(
        tolerant_markdown_source(_gfm_task_lists(md or ""))
    )
    # Typora-style ==highlight== → <mark> before Markdown HTML pass
    source = _HIGHLIGHT_RE.sub(r"<mark>\1</mark>", source)
    if md_lib is not None:
        try:
            body = md_lib.markdown(source, extensions=_MD_EXTENSIONS)
        except Exception:  # noqa: BLE001 — fall back if an extension missing
            body = md_lib.markdown(source, extensions=["extra", "nl2br", "sane_lists"])
    else:
        escaped = (
            source.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        )
        body = f"<pre>{escaped}</pre>"
    if abs(zoom - 1.0) < 0.001:
        img_css = "img{max-width:100%;height:auto;}"
    else:
        pct = max(10, int(round(zoom * 100)))
        img_css = f"img{{width:{pct}%;height:auto;max-width:none;}}"
    return (
        "<style>"
        "body{font-family:Segoe UI,Microsoft YaHei,sans-serif;font-size:14px;"
        "line-height:1.55;color:#222;word-wrap:break-word;}"
        "h1,h2,h3,h4,h5,h6{margin:0.8em 0 0.35em;font-weight:700;}"
        "h1{font-size:1.6em;border-bottom:1px solid #e5e5e5;padding-bottom:0.2em;}"
        "h2{font-size:1.35em;border-bottom:1px solid #eee;padding-bottom:0.15em;}"
        "h3{font-size:1.15em;}"
        "p{margin:0.45em 0;}"
        "blockquote{margin:0.6em 0;padding:0.35em 0.9em;color:#555;"
        "border-left:4px solid #ddd;background:#fafafa;}"
        "ul,ol{padding-left:1.6em;margin:0.4em 0;}"
        "li{margin:0.15em 0;}"
        "hr{border:none;border-top:1px solid #ddd;margin:1em 0;}"
        "a{color:#0366d6;}"
        "mark{background:#ffe58f;padding:0 0.15em;}"
        "pre,code{font-family:Consolas,Courier New,monospace;}"
        "code{background:#f3f3f3;padding:0.1em 0.35em;border-radius:3px;}"
        "pre{background:#f5f5f5;padding:10px;border-radius:6px;overflow:auto;}"
        "pre code{background:transparent;padding:0;}"
        "table{border-collapse:collapse;margin:0.6em 0;}"
        "th,td{border:1px solid #ccc;padding:6px 10px;}"
        "th{background:#f6f8fa;}"
        ".admonition{border-left:4px solid #0366d6;background:#f1f8ff;"
        "padding:0.5em 0.8em;margin:0.7em 0;}"
        f"{img_css}"
        "</style>"
        + body
    )


def count_note_stats(text: str) -> tuple[int, int, int]:
    """Return (chars, words_cjk_aware, lines)."""
    raw = text or ""
    chars = len(raw.replace("\r\n", "\n").replace("\r", "\n"))
    lines = raw.count("\n") + (1 if raw else 0)
    # CJK chars count as words; Latin runs count as words
    cjk = len(re.findall(r"[\u4e00-\u9fff]", raw))
    latin = len(re.findall(r"[A-Za-z0-9_]+", raw))
    return chars, cjk + latin, lines


class SlashMenu(QListWidget):
    chosen = Signal(str, int)  # insert_text, cursor_back

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMaximumHeight(260)
        self.setMinimumWidth(220)
        self.itemActivated.connect(self._emit_item)
        self.itemClicked.connect(self._emit_item)
        self._all = list(_SLASH_ITEMS)

    def open_filtered(self, query: str, global_pos: QPoint) -> None:
        q = (query or "").strip().lower()
        self.clear()
        for label, insert, back in self._all:
            if not q or q in label.lower() or q in insert.lower():
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, (insert, back))
                self.addItem(item)
        if self.count() == 0:
            self.hide()
            return
        self.setCurrentRow(0)
        self.move(global_pos)
        self.show()
        self.setFocus(Qt.FocusReason.PopupFocusReason)

    def _emit_item(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        insert, back = data
        self.chosen.emit(insert, int(back))
        self.hide()

    def keyPressEvent(self, event) -> None:  # noqa: ANN001, N802
        if event.key() in (Qt.Key.Key_Escape,):
            self.hide()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            item = self.currentItem()
            if item:
                self._emit_item(item)
            event.accept()
            return
        super().keyPressEvent(event)


class MarkdownSourceEdit(QPlainTextEdit):
    slash_triggered = Signal(str, QPoint)  # query, global caret pos
    slash_closed = Signal()

    def __init__(self, owner: NoteEdit, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._owner = owner
        self.setAcceptDrops(True)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)

    def canInsertFromMimeData(self, source) -> bool:  # noqa: ANN001, N802
        if source is None:
            return False
        if source.hasImage():
            return True
        if source.hasUrls() and any(_url_is_image(u) for u in source.urls()):
            return True
        return super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source) -> None:  # noqa: ANN001, N802
        if source is None:
            return
        if source.hasImage():
            image = _coerce_image(source.imageData())
            if image is not None and self._owner.insert_image(image):
                return
        if source.hasUrls():
            inserted = False
            for url in source.urls():
                image = _image_from_url(url)
                if image is not None and self._owner.insert_image(image):
                    inserted = True
            if inserted:
                return
        # Smart paste: if HTML heading/list-ish, keep as markdown-ish plain
        if source.hasHtml() and not source.hasImage():
            html = source.html() or ""
            if "<" in html and md_lib is not None:
                # Prefer plain text if available; Typora converts HTML→md.
                # Here keep plain text to avoid dumping raw HTML into notes.
                pass
        super().insertFromMimeData(source)

    def contextMenuEvent(self, event) -> None:  # noqa: ANN001, N802
        menu = self.createStandardContextMenu()
        menu.addSeparator()
        for label, slot in (
            ("加粗", self._owner.act_bold),
            ("斜体", self._owner.act_italic),
            ("删除线", self._owner.act_strike),
            ("行内代码", self._owner.act_inline_code),
            ("链接", self._owner.act_link),
        ):
            act = QAction(label, menu)
            act.triggered.connect(slot)
            menu.addAction(act)
        menu.addSeparator()
        insert_act = QAction("插入图片…", menu)
        insert_act.triggered.connect(self._owner.insert_image_from_file)
        paste_act = QAction("粘贴图片", menu)
        paste_act.triggered.connect(self._owner.paste_image_from_clipboard)
        menu.addAction(insert_act)
        menu.addAction(paste_act)
        menu.exec(event.globalPos())

    def keyPressEvent(self, event) -> None:  # noqa: ANN001, N802
        key = event.key()
        mods = event.modifiers()

        if key == Qt.Key.Key_Escape and self._owner.slash_menu.isVisible():
            self._owner.slash_menu.hide()
            event.accept()
            return

        if key == Qt.Key.Key_Tab and not (mods & Qt.KeyboardModifier.ControlModifier):
            if self._owner.slash_menu.isVisible():
                event.accept()
                return
            if mods & Qt.KeyboardModifier.ShiftModifier:
                self._owner.outdent_selection()
            else:
                self._owner.indent_selection()
            event.accept()
            return

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            mods & Qt.KeyboardModifier.ControlModifier
        ):
            if self._owner.slash_menu.isVisible():
                item = self._owner.slash_menu.currentItem()
                if item:
                    self._owner.slash_menu._emit_item(item)  # noqa: SLF001
                event.accept()
                return
            if self._continue_list_on_enter():
                event.accept()
                return

        super().keyPressEvent(event)

        if event.text() == "/" or (
            self._owner.slash_menu.isVisible() and event.text()
        ):
            self._maybe_emit_slash()
        elif key in (
            Qt.Key.Key_Space,
            Qt.Key.Key_Backspace,
            Qt.Key.Key_Delete,
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
        ):
            if self._owner.slash_menu.isVisible():
                self._maybe_emit_slash()

    def _caret_global_pos(self) -> QPoint:
        cursor = self.textCursor()
        rect: QRect = self.cursorRect(cursor)
        return self.mapToGlobal(rect.bottomLeft())

    def _slash_query(self) -> str | None:
        cursor = self.textCursor()
        block = cursor.block()
        text = block.text()
        col = cursor.position() - block.position()
        left = text[:col]
        m = re.search(r"(?:^|\s)/([^\s]*)$", left)
        if not m:
            return None
        return m.group(1)

    def _maybe_emit_slash(self) -> None:
        query = self._slash_query()
        if query is None:
            self.slash_closed.emit()
            return
        self.slash_triggered.emit(query, self._caret_global_pos())

    def _continue_list_on_enter(self) -> bool:
        cursor = self.textCursor()
        if cursor.hasSelection():
            return False
        block = cursor.block()
        text = block.text()
        m = _LIST_LINE_RE.match(text)
        if not m:
            return False
        indent, marker, body = m.group(1), m.group(2), m.group(3)
        # Empty list item → exit list
        if not body.strip():
            cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
            cursor.removeSelectedText()
            cursor.insertText("\n")
            return True
        # Ordered list: increment
        next_marker = marker
        om = re.match(r"^(\d+)([.)]\s+)$", marker)
        if om:
            next_marker = f"{int(om.group(1)) + 1}{om.group(2)}"
        cursor.insertText(f"\n{indent}{next_marker}")
        return True


class NotePreview(QTextBrowser):
    zoom_delta = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setOpenExternalLinks(True)
        self.setReadOnly(True)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = 1 if event.angleDelta().y() > 0 else -1
            self.zoom_delta.emit(delta)
            event.accept()
            return
        super().wheelEvent(event)


class NoteEdit(QWidget):
    """Typora-inspired Markdown notes with toolbar, shortcuts and live preview."""

    textChanged = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._card_id: str | None = None
        self._zoom = 1.0
        self._view_mode = "split"  # split | edit | preview
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(120)
        self._preview_timer.timeout.connect(self._refresh_preview)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        title = QLabel("我的注解")
        title.setStyleSheet("font-weight: 600;")
        header.addWidget(title)
        self.stats_label = QLabel("")
        self.stats_label.setStyleSheet("color:#888;font-size:11px;")
        header.addWidget(self.stats_label)
        header.addStretch(1)

        self.mode_btn = QToolButton()
        self.mode_btn.setText("分栏")
        self.mode_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        mode_menu = QMenu(self.mode_btn)
        for label, mode in (("分栏预览", "split"), ("仅编辑", "edit"), ("仅预览", "preview")):
            act = mode_menu.addAction(label)
            act.triggered.connect(lambda _=False, m=mode: self.set_view_mode(m))
        self.mode_btn.setMenu(mode_menu)

        self.insert_btn = QPushButton("图片")
        self.insert_btn.clicked.connect(self.insert_image_from_file)
        self.fit_btn = QPushButton("适应")
        self.fit_btn.clicked.connect(self.fit_images)
        self.zoom_out_btn = QPushButton("−")
        self.zoom_out_btn.setFixedWidth(28)
        self.zoom_out_btn.clicked.connect(lambda: self.nudge_zoom(-1))
        self.zoom_label = QLabel("100%")
        self.zoom_label.setMinimumWidth(40)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_in_btn = QPushButton("+")
        self.zoom_in_btn.setFixedWidth(28)
        self.zoom_in_btn.clicked.connect(lambda: self.nudge_zoom(1))
        for btn in (
            self.mode_btn,
            self.insert_btn,
            self.fit_btn,
            self.zoom_out_btn,
            self.zoom_in_btn,
        ):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        header.addWidget(self.mode_btn)
        header.addWidget(self.insert_btn)
        header.addWidget(self.fit_btn)
        header.addWidget(self.zoom_out_btn)
        header.addWidget(self.zoom_label)
        header.addWidget(self.zoom_in_btn)

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(2)
        self._toolbar_btns: list[QPushButton] = []
        for label, tip, slot in (
            ("H", "标题 Ctrl+1…6", self._heading_menu),
            ("B", "加粗 Ctrl+B", self.act_bold),
            ("I", "斜体 Ctrl+I", self.act_italic),
            ("U", "下划线 Ctrl+U", self.act_underline),
            ("S", "删除线 Alt+Shift+5", self.act_strike),
            ("`", "行内代码", self.act_inline_code),
            ("<>", "代码块 Ctrl+Shift+K", self.act_code_fence),
            ("链", "链接 Ctrl+K", self.act_link),
            ("“", "引用 Ctrl+Shift+Q", self.act_quote),
            ("•", "无序列表 Ctrl+Shift+]", self.act_ul),
            ("1.", "有序列表 Ctrl+Shift+[", self.act_ol),
            ("☑", "任务列表 Ctrl+Shift+X", self.act_task),
            ("表", "表格 Ctrl+T", self.act_table),
            ("—", "分隔线", self.act_hr),
            ("$", "数学块 Ctrl+Shift+M", self.act_math),
            ("==", "高亮", self.act_highlight),
        ):
            btn = QPushButton(label)
            btn.setToolTip(tip)
            btn.setFixedHeight(26)
            btn.setMinimumWidth(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(slot)
            toolbar.addWidget(btn)
            self._toolbar_btns.append(btn)
        toolbar.addStretch(1)
        tip = QLabel("输入 / 插入块")
        tip.setStyleSheet("color:#999;font-size:11px;")
        toolbar.addWidget(tip)

        self.source = MarkdownSourceEdit(self)
        self.source.setPlaceholderText(
            "Typora 风格 Markdown：输入 / 插入标题、列表、表格、代码块…\n"
            "Ctrl+B 加粗 · Ctrl+I 斜体 · Ctrl+K 链接 · Ctrl+T 表格 · "
            "Ctrl+1–6 标题 · Tab 缩进\n"
            "Ctrl+V 粘贴图片；预览 Ctrl+滚轮缩放。"
        )
        self.source.textChanged.connect(self._on_source_changed)
        self.source.slash_triggered.connect(self._on_slash)
        self.source.slash_closed.connect(self._hide_slash)

        self.preview = NotePreview()
        self.preview.zoom_delta.connect(self.nudge_zoom)
        self.preview.setPlaceholderText("预览")

        self.slash_menu = SlashMenu(self)
        self.slash_menu.chosen.connect(self._apply_slash)
        self.slash_menu.hide()

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.source)
        split.addWidget(self.preview)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        split.setSizes([280, 280])
        self._split = split

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addLayout(header)
        layout.addLayout(toolbar)
        layout.addWidget(split, stretch=1)

        self._install_shortcuts()
        self._refresh_preview()
        self._update_stats()

    # ----- shortcuts (Typora Windows bindings where practical) -----

    def _install_shortcuts(self) -> None:
        pairs: list[tuple[str, object]] = [
            ("Ctrl+B", self.act_bold),
            ("Ctrl+I", self.act_italic),
            ("Ctrl+U", self.act_underline),
            ("Alt+Shift+5", self.act_strike),
            ("Ctrl+K", self.act_link),
            ("Ctrl+Shift+I", self.insert_image_from_file),
            ("Ctrl+Shift+K", self.act_code_fence),
            ("Ctrl+Shift+Q", self.act_quote),
            ("Ctrl+Shift+]", self.act_ul),
            ("Ctrl+Shift+[", self.act_ol),
            ("Ctrl+Shift+X", self.act_task),
            ("Ctrl+T", self.act_table),
            ("Ctrl+Shift+M", self.act_math),
            ("Ctrl+\\", self.act_clear_format),
            ("Ctrl+Shift+C", self.copy_as_markdown),
        ]
        for i in range(1, 7):
            pairs.append((f"Ctrl+{i}", lambda _=False, n=i: self.act_heading(n)))
        pairs.append(("Ctrl+0", lambda: self.act_heading(0)))
        for seq, slot in pairs:
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(slot)

    def installEventFilter(self, filter_obj: QObject) -> None:  # noqa: N802
        super().installEventFilter(filter_obj)
        self.source.installEventFilter(filter_obj)

    def set_card_id(self, card_id: str | None) -> None:
        self._card_id = card_id
        self._zoom = 1.0
        self._sync_zoom_label()

    def to_markdown(self) -> str:
        return self.source.toPlainText()

    def load_note(self, text: str) -> None:
        raw = text or ""
        if note_is_html(raw):
            raw = html_note_to_markdown(raw)
        self._zoom = 1.0
        self._sync_zoom_label()
        self.source.setPlainText(raw)
        self._refresh_preview()
        self._update_stats()

    def clear(self) -> None:
        self.source.clear()
        self.preview.clear()
        self._zoom = 1.0
        self._sync_zoom_label()
        self._update_stats()

    def setPlaceholderText(self, text: str) -> None:  # noqa: N802
        self.source.setPlaceholderText(text)

    def setFont(self, font: QFont) -> None:  # noqa: N802
        self.source.setFont(font)
        super().setFont(font)

    def set_view_mode(self, mode: str) -> None:
        self._view_mode = mode
        if mode == "edit":
            self.source.show()
            self.preview.hide()
            self.mode_btn.setText("编辑")
        elif mode == "preview":
            self.source.hide()
            self.preview.show()
            self._refresh_preview()
            self.mode_btn.setText("预览")
        else:
            self.source.show()
            self.preview.show()
            self.mode_btn.setText("分栏")
            self._split.setSizes([280, 280])

    # ----- images -----

    def insert_image(self, image: QImage) -> bool:
        if self._card_id is None or image is None or image.isNull():
            return False
        saved = _maybe_downscale_for_disk(image)
        folder = card_image_dir(self._card_id)
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{uuid.uuid4().hex}.png"
        path = folder / name
        if not saved.save(str(path), "PNG"):
            return False
        rel = f"{NOTES_IMAGE_DIR}/{folder.name}/{name}"
        snippet = f"\n![图片]({rel})\n"
        self.source.insertPlainText(snippet)
        return True

    def insert_image_from_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "插入图片",
            "",
            "图片 (*.png *.jpg *.jpeg *.gif *.bmp *.webp);;所有文件 (*)",
        )
        if not path:
            return
        image = QImage(path)
        if not image.isNull():
            self.insert_image(image)

    def paste_image_from_clipboard(self) -> None:
        clip = QApplication.clipboard()
        if clip is None:
            return
        mime = clip.mimeData()
        if mime is not None:
            self.source.insertFromMimeData(mime)

    def fit_images(self) -> None:
        self._zoom = 1.0
        self._sync_zoom_label()
        self._refresh_preview()

    def nudge_zoom(self, direction: int) -> None:
        if direction > 0:
            self._zoom = min(_ZOOM_MAX, round(self._zoom + _ZOOM_STEP, 2))
        else:
            self._zoom = max(_ZOOM_MIN, round(self._zoom - _ZOOM_STEP, 2))
        self._sync_zoom_label()
        self._refresh_preview()

    def _sync_zoom_label(self) -> None:
        self.zoom_label.setText(f"{int(round(self._zoom * 100))}%")

    # ----- formatting helpers -----

    def _focus_source(self) -> None:
        self.source.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _wrap_selection(self, left: str, right: str | None = None, placeholder: str = "") -> None:
        self._focus_source()
        right = left if right is None else right
        cursor = self.source.textCursor()
        selected = cursor.selectedText().replace("\u2029", "\n")
        if selected:
            cursor.insertText(f"{left}{selected}{right}")
        else:
            cursor.insertText(f"{left}{placeholder}{right}")
            if placeholder:
                for _ in range(len(right) + len(placeholder)):
                    self.source.moveCursor(QTextCursor.MoveOperation.Left)
                cursor = self.source.textCursor()
                cursor.movePosition(
                    QTextCursor.MoveOperation.Right,
                    QTextCursor.MoveMode.KeepAnchor,
                    len(placeholder),
                )
                self.source.setTextCursor(cursor)
            else:
                for _ in range(len(right)):
                    self.source.moveCursor(QTextCursor.MoveOperation.Left)

    def _toggle_line_prefix(self, prefix: str) -> None:
        self._focus_source()
        cursor = self.source.textCursor()
        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        cursor.setPosition(start)
        start_block = cursor.blockNumber()
        cursor.setPosition(end)
        end_block = cursor.blockNumber()
        cursor.beginEditBlock()
        for bn in range(start_block, end_block + 1):
            block = self.source.document().findBlockByNumber(bn)
            text = block.text()
            c = QTextCursor(block)
            c.select(QTextCursor.SelectionType.BlockUnderCursor)
            # BlockUnderCursor includes trailing newline; rewrite carefully
            c = QTextCursor(block)
            c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            c.movePosition(
                QTextCursor.MoveOperation.EndOfBlock,
                QTextCursor.MoveMode.KeepAnchor,
            )
            if text.startswith(prefix):
                c.insertText(text[len(prefix) :])
            elif re.match(r"^#{1,6}\s+", text) and prefix.startswith("#"):
                c.insertText(re.sub(r"^#{1,6}\s+", prefix, text))
            else:
                c.insertText(prefix + text)
        cursor.endEditBlock()

    def act_bold(self) -> None:
        self._wrap_selection("**", "**", "加粗")

    def act_italic(self) -> None:
        self._wrap_selection("*", "*", "斜体")

    def act_underline(self) -> None:
        self._wrap_selection("<u>", "</u>", "下划线")

    def act_strike(self) -> None:
        self._wrap_selection("~~", "~~", "删除线")

    def act_inline_code(self) -> None:
        self._wrap_selection("`", "`", "code")

    def act_highlight(self) -> None:
        self._wrap_selection("==", "==", "高亮")

    def act_link(self) -> None:
        self._focus_source()
        cursor = self.source.textCursor()
        selected = cursor.selectedText().replace("\u2029", "\n") or "链接文字"
        cursor.insertText(f"[{selected}](https://)")
        for _ in range(1):
            self.source.moveCursor(QTextCursor.MoveOperation.Left)

    def act_code_fence(self) -> None:
        self._focus_source()
        cursor = self.source.textCursor()
        selected = cursor.selectedText().replace("\u2029", "\n")
        body = selected if selected else ""
        cursor.insertText(f"```python\n{body}\n```")
        if not selected:
            for _ in range(4):
                self.source.moveCursor(QTextCursor.MoveOperation.Left)

    def act_math(self) -> None:
        self._wrap_selection("$$\n", "\n$$", "")

    def act_quote(self) -> None:
        self._toggle_line_prefix("> ")

    def act_ul(self) -> None:
        self._toggle_line_prefix("- ")

    def act_ol(self) -> None:
        self._toggle_line_prefix("1. ")

    def act_task(self) -> None:
        self._toggle_line_prefix("- [ ] ")

    def act_hr(self) -> None:
        self._focus_source()
        self.source.insertPlainText("\n---\n")

    def act_table(self) -> None:
        self._focus_source()
        self.source.insertPlainText(
            "| 列1 | 列2 | 列3 |\n| --- | --- | --- |\n|  |  |  |\n"
        )

    def act_heading(self, level: int) -> None:
        self._focus_source()
        cursor = self.source.textCursor()
        block = cursor.block()
        text = block.text()
        stripped = re.sub(r"^#{1,6}\s+", "", text)
        c = QTextCursor(block)
        c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        c.movePosition(
            QTextCursor.MoveOperation.EndOfBlock,
            QTextCursor.MoveMode.KeepAnchor,
        )
        if level <= 0:
            c.insertText(stripped)
        else:
            c.insertText("#" * level + " " + stripped)

    def _heading_menu(self) -> None:
        menu = QMenu(self)
        for i in range(1, 7):
            act = menu.addAction(f"标题 {i}    Ctrl+{i}")
            act.triggered.connect(lambda _=False, n=i: self.act_heading(n))
        act0 = menu.addAction("正文    Ctrl+0")
        act0.triggered.connect(lambda: self.act_heading(0))
        btn = self.sender()
        if isinstance(btn, QWidget):
            menu.exec(btn.mapToGlobal(btn.rect().bottomLeft()))
        else:
            menu.exec(self.mapToGlobal(QPoint(0, 0)))

    def act_clear_format(self) -> None:
        self._focus_source()
        cursor = self.source.textCursor()
        selected = cursor.selectedText().replace("\u2029", "\n")
        if not selected:
            return
        text = selected
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
        text = re.sub(r"\*(.+?)\*", r"\1", text)
        text = re.sub(r"~~(.+?)~~", r"\1", text)
        text = re.sub(r"==(.+?)==", r"\1", text)
        text = re.sub(r"`(.+?)`", r"\1", text)
        text = re.sub(r"<u>(.+?)</u>", r"\1", text, flags=re.I)
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
        cursor.insertText(text)

    def copy_as_markdown(self) -> None:
        clip = QApplication.clipboard()
        if clip is None:
            return
        cursor = self.source.textCursor()
        text = cursor.selectedText().replace("\u2029", "\n")
        if not text:
            text = self.to_markdown()
        clip.setText(text)

    def indent_selection(self) -> None:
        self._toggle_indent(True)

    def outdent_selection(self) -> None:
        self._toggle_indent(False)

    def _toggle_indent(self, indent: bool) -> None:
        cursor = self.source.textCursor()
        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        cursor.setPosition(start)
        start_block = cursor.blockNumber()
        cursor.setPosition(end)
        end_block = cursor.blockNumber()
        cursor.beginEditBlock()
        for bn in range(start_block, end_block + 1):
            block = self.source.document().findBlockByNumber(bn)
            text = block.text()
            c = QTextCursor(block)
            c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            c.movePosition(
                QTextCursor.MoveOperation.EndOfBlock,
                QTextCursor.MoveMode.KeepAnchor,
            )
            if indent:
                c.insertText("    " + text)
            else:
                c.insertText(re.sub(r"^( {1,4}|\t)", "", text))
        cursor.endEditBlock()

    # ----- slash menu -----

    def _on_slash(self, query: str, global_pos: QPoint) -> None:
        self.slash_menu.open_filtered(query, global_pos + QPoint(0, 4))

    def _hide_slash(self) -> None:
        self.slash_menu.hide()

    def _apply_slash(self, insert: str, cursor_back: int) -> None:
        self._focus_source()
        cursor = self.source.textCursor()
        block = cursor.block()
        text = block.text()
        col = cursor.position() - block.position()
        left = text[:col]
        m = re.search(r"(?:^|\s)(/[^\s]*)$", left)
        if not m:
            return
        token = m.group(1)
        # delete /query
        for _ in range(len(token)):
            cursor.deletePreviousChar()
        cursor.insertText(insert)
        for _ in range(cursor_back):
            self.source.moveCursor(QTextCursor.MoveOperation.Left)
        self.slash_menu.hide()

    # ----- preview / stats -----

    def _on_source_changed(self) -> None:
        self._preview_timer.start()
        self._update_stats()
        self.textChanged.emit()

    def _update_stats(self) -> None:
        chars, words, lines = count_note_stats(self.to_markdown())
        if chars == 0:
            self.stats_label.setText("")
        else:
            self.stats_label.setText(f"{chars} 字 · {words} 词 · {lines} 行")

    def _refresh_preview(self) -> None:
        html = render_note_markdown(self.to_markdown(), zoom=self._zoom)
        self.preview.document().setBaseUrl(runtime_base_url())
        self.preview.setHtml(html)
