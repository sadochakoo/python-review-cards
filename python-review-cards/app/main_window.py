from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QObject,
    QRect,
    QSettings,
    Qt,
    QThread,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTextBrowser,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

try:
    import markdown as md_lib
except ImportError:  # pragma: no cover
    md_lib = None

from .judge import JudgeReport, format_judge_report, judge_card
from .markdown_loader import load_cards_from_path
from .models import Card, CardType
from .note_edit import NoteEdit, serialize_note
from .runner import (
    LIB_RUN_TIMEOUT_SEC,
    RunResult,
    looks_like_gui,
    run_python,
    start_python_gui,
)
from .runtime_env import (
    DetectedPython,
    curated_packages_summary,
    discover_installed_pythons,
    load_python_preference,
    missing_runtime_message,
    probe_python,
    resolve_runtime_python,
    runtime_status_text,
    setup_runtime,
)
from .user_data import (
    COLOR_KEYS,
    COLOR_LABELS,
    COLOR_STYLES,
    UserDataStore,
)

# Base UI sizes (pt) — larger for readability
BASE_POINT = 12
TITLE_POINT = 16
EDITOR_POINT = 13
PROMPT_CSS_PX = 16
NOTE_POINT = 12

# Python code editor: soft-tab indent (never insert '\t')
CODE_INDENT = "    "


class CodeEditor(QPlainTextEdit):
    """Code pane: Tab / Shift+Tab indent with 4 spaces; tab stops match."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._sync_tab_stop()

    def setFont(self, font: QFont) -> None:  # noqa: N802
        super().setFont(font)
        self._sync_tab_stop()

    def _sync_tab_stop(self) -> None:
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)

    def keyPressEvent(self, event) -> None:  # noqa: ANN001, N802
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if key == Qt.Key.Key_Backtab or (
            key == Qt.Key.Key_Tab
            and not ctrl
            and bool(mods & Qt.KeyboardModifier.ShiftModifier)
        ):
            self._indent_blocks(indent=False)
            event.accept()
            return
        if key == Qt.Key.Key_Tab and not ctrl:
            cursor = self.textCursor()
            if cursor.hasSelection():
                self._indent_blocks(indent=True)
            else:
                cursor.insertText(CODE_INDENT)
            event.accept()
            return
        super().keyPressEvent(event)

    def _indent_blocks(self, *, indent: bool) -> None:
        cursor = self.textCursor()
        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        cursor.setPosition(start)
        start_block = cursor.blockNumber()
        cursor.setPosition(end)
        end_block = cursor.blockNumber()
        edit = self.textCursor()
        edit.beginEditBlock()
        for bn in range(start_block, end_block + 1):
            block = self.document().findBlockByNumber(bn)
            text = block.text()
            c = QTextCursor(block)
            c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            c.movePosition(
                QTextCursor.MoveOperation.EndOfBlock,
                QTextCursor.MoveMode.KeepAnchor,
            )
            if indent:
                c.insertText(CODE_INDENT + text)
            else:
                c.insertText(re.sub(r"^( {1,4}|\t)", "", text))
        edit.endEditBlock()
LIST_POINT = 12


class _CodeJobWorker(QThread):
    """Run / judge student code off the Qt UI thread."""

    chunk = Signal(str, str)  # text, stream ("stdout"|"stderr"|"meta")
    run_finished = Signal(object, list)  # RunResult, prefix chunks
    judge_finished = Signal(object)  # JudgeReport

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._kind = "run"
        self._code = ""
        self._stdin = ""
        self._timeout = 2.0
        self._prefixes: list[str] = []
        self._card: Card | None = None
        self._gui = False

    def configure_run(
        self,
        *,
        code: str,
        stdin_data: str,
        timeout: float,
        prefixes: list[str],
        gui: bool,
    ) -> None:
        self._kind = "run"
        self._code = code
        self._stdin = stdin_data
        self._timeout = timeout
        self._prefixes = list(prefixes)
        self._gui = gui
        self._card = None

    def configure_judge(self, card: Card, code: str) -> None:
        self._kind = "judge"
        self._card = card
        self._code = code
        self._gui = False
        self._prefixes = []

    def run(self) -> None:  # noqa: N802
        if self._kind == "judge":
            assert self._card is not None
            report = judge_card(self._card, self._code)
            self.judge_finished.emit(report)
            return

        if self._gui:
            result = start_python_gui(self._code)
            self.run_finished.emit(result, self._prefixes)
            return

        def _on_output(text: str, stream: str) -> None:
            self.chunk.emit(text, stream)

        result = run_python(
            self._code,
            stdin_data=self._stdin,
            timeout=self._timeout,
            on_output=_on_output,
        )
        self.run_finished.emit(result, self._prefixes)


class ColorMarkDelegate(QStyledItemDelegate):
    """Paint a left color strip on marked list items."""

    STRIP = 5

    def initStyleOption(self, option: QStyleOptionViewItem, index) -> None:  # noqa: ANN001
        super().initStyleOption(option, index)
        option.features |= QStyleOptionViewItem.ViewItemFeature.WrapText
        option.textElideMode = Qt.TextElideMode.ElideNone

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # noqa: ANN001
        color_key = index.data(Qt.ItemDataRole.UserRole + 1)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        if color_key and color_key in COLOR_STYLES:
            accent, _tint = COLOR_STYLES[color_key]
            painter.save()
            painter.fillRect(
                QRect(option.rect.left(), option.rect.top(), self.STRIP, option.rect.height()),
                QColor(accent),
            )
            painter.restore()
            # Indent content so text clears the strip
            opt.rect = option.rect.adjusted(self.STRIP + 2, 0, 0, 0)
        super().paint(painter, opt, index)

    def sizeHint(self, option: QStyleOptionViewItem, index):  # noqa: ANN001
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        widget = option.widget
        width = option.rect.width()
        if width <= 0 and widget is not None:
            width = max(widget.contentsRect().width(), 280)
        opt.rect.setWidth(width)
        hint = super().sizeHint(opt, index)
        if hint.height() < 36:
            hint.setHeight(36)
        return hint


class PythonVersionDialog(QDialog):
    """Pick which system Python bootstraps runtime/venv-X.Y."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("选择 Python 版本")
        self.setMinimumWidth(560)
        self._custom: DetectedPython | None = None

        layout = QVBoxLayout(self)
        tip = QLabel(
            "题目「运行 / 评测」使用应用目录下的 sidecar 虚拟环境。\n"
            "请选择用于创建该环境的本机 Python（建议 3.10+）。"
        )
        tip.setWordWrap(True)
        layout.addWidget(tip)

        form = QFormLayout()
        self.combo = QComboBox()
        self.combo.setMinimumWidth(420)
        form.addRow("已检测到的 Python：", self.combo)
        layout.addLayout(form)

        row = QHBoxLayout()
        self.refresh_btn = QPushButton("刷新列表")
        self.refresh_btn.clicked.connect(self._reload)
        self.browse_btn = QPushButton("浏览 python.exe…")
        self.browse_btn.clicked.connect(self._browse)
        row.addWidget(self.refresh_btn)
        row.addWidget(self.browse_btn)
        row.addStretch(1)
        layout.addLayout(row)

        self.detail = QLabel("")
        self.detail.setStyleSheet("color: #555;")
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)

        self.combo.currentIndexChanged.connect(self._on_combo_changed)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("应用并配置运行环境")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._reload()

    def _reload(self) -> None:
        self.combo.blockSignals(True)
        self.combo.clear()
        installed = discover_installed_pythons()
        pref = load_python_preference()
        pref_path = str(pref.get("bootstrap_python", "")).lower()

        if not installed and self._custom is None:
            self.combo.addItem("（未检测到可用 Python — 请浏览 python.exe）", None)
        for dp in installed:
            self.combo.addItem(dp.label, dp)

        if self._custom is not None:
            # Ensure custom entry is present
            already = any(
                self.combo.itemData(i) is not None
                and Path(self.combo.itemData(i).path).resolve()
                == self._custom.path.resolve()
                for i in range(self.combo.count())
            )
            if not already:
                self.combo.insertItem(0, f"[浏览] {self._custom.label}", self._custom)

        # Select preference if possible
        select = 0
        for i in range(self.combo.count()):
            data = self.combo.itemData(i)
            if data is None:
                continue
            if pref_path and str(data.path).lower() == pref_path:
                select = i
                break
        self.combo.setCurrentIndex(select)
        self.combo.blockSignals(False)
        self._on_combo_changed()

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 python.exe",
            "",
            "Python (python.exe);;All files (*)",
        )
        if not path:
            return
        probed = probe_python(path)
        if probed is None:
            QMessageBox.warning(
                self,
                "无效的解释器",
                "无法使用该文件作为 Python 解释器。\n\n"
                "请选择真正的 python.exe（不要选 Microsoft Store 占位程序，"
                "也不要选本应用的 .exe）。",
            )
            return
        self._custom = DetectedPython(
            path=probed.path,
            version=probed.version,
            version_full=probed.version_full,
            source="custom",
        )
        self._reload()
        # Select the custom one
        for i in range(self.combo.count()):
            data = self.combo.itemData(i)
            if data is not None and data.path == self._custom.path:
                self.combo.setCurrentIndex(i)
                break

    def _on_combo_changed(self) -> None:
        data = self.combo.currentData()
        if data is None:
            self.detail.setText("请安装 Python 3.10+ 或浏览到本机 python.exe。")
            return
        self.detail.setText(
            f"将创建 / 使用：runtime\\venv-{data.version}\n"
            f"解释器：{data.path}"
        )

    def selected_python(self) -> DetectedPython | None:
        return self.combo.currentData()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Python 复习卡片")
        self.resize(1200, 760)

        self.cards: list[Card] = []
        self.index: int = -1
        self._answer_revealed: bool = False
        self._user_data = UserDataStore()
        self._note_card_id: str | None = None
        self._note_timer = QTimer(self)
        self._note_timer.setSingleShot(True)
        self._note_timer.setInterval(500)
        self._note_timer.timeout.connect(self._flush_note)
        self._draft_card_id: str | None = None
        self._draft_timer = QTimer(self)
        self._draft_timer.setSingleShot(True)
        self._draft_timer.setInterval(400)
        self._draft_timer.timeout.connect(self._flush_draft)
        self._loading_editor = False
        self._code_busy = False
        self._run_live_prefixes: list[str] = []
        self._run_stream_stdout: list[str] = []
        self._run_stream_stderr: list[str] = []
        self._code_worker = _CodeJobWorker(self)
        self._code_worker.chunk.connect(self._on_run_chunk)
        self._code_worker.run_finished.connect(self._on_run_finished)
        self._code_worker.judge_finished.connect(self._on_judge_finished)
        self._ui_settings = QSettings("PythonReviewCards", "PythonReviewCards")
        self._hide_errors = bool(
            self._ui_settings.value("hide_errors", False, type=bool)
        )

        self._build_ui()
        self._build_menu()
        self._update_nav_state()
        self._refresh_runtime_status()

    # ----- UI construction -----

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 8)

        self.card_list = QListWidget()
        self.card_list.setMinimumWidth(300)
        self.card_list.setMaximumWidth(440)
        self.card_list.setWordWrap(True)
        self.card_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.card_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        list_font = QFont()
        list_font.setPointSize(LIST_POINT)
        self.card_list.setFont(list_font)
        self.card_list.setItemDelegate(ColorMarkDelegate(self.card_list))
        self.card_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.card_list.customContextMenuRequested.connect(self._on_list_context_menu)
        self.card_list.currentRowChanged.connect(self._on_list_row_changed)
        root.addWidget(self.card_list)

        main_split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(main_split, stretch=1)

        # Left: problem + annotation
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.title_label = QLabel("请导入 Markdown 题目")
        title_font = QFont()
        title_font.setPointSize(TITLE_POINT)
        title_font.setBold(True)
        self.title_label.setFont(title_font)
        self.title_label.setWordWrap(True)
        self.title_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
        )
        self.title_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.meta_label = QLabel("")
        self.meta_label.setStyleSheet(f"color: #666; font-size: {BASE_POINT}pt;")
        self.prompt_view = QTextBrowser()
        self.prompt_view.setOpenExternalLinks(True)
        self.prompt_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.prompt_view.customContextMenuRequested.connect(self._on_prompt_context_menu)
        left_layout.addWidget(self.title_label)
        left_layout.addWidget(self.meta_label)

        self.note_edit = NoteEdit()
        note_font = QFont()
        note_font.setPointSize(NOTE_POINT)
        self.note_edit.setFont(note_font)
        self.note_edit.setMinimumHeight(160)
        self.note_edit.textChanged.connect(self._on_note_text_changed)
        self.note_edit.setEnabled(False)

        prompt_and_notes = QSplitter(Qt.Orientation.Vertical)
        prompt_and_notes.addWidget(self.prompt_view)
        prompt_and_notes.addWidget(self.note_edit)
        prompt_and_notes.setStretchFactor(0, 3)
        prompt_and_notes.setStretchFactor(1, 2)
        prompt_and_notes.setSizes([400, 280])
        left_layout.addWidget(prompt_and_notes, stretch=1)
        main_split.addWidget(left)

        # Right: IDE
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)

        btn_row = QHBoxLayout()
        self.run_btn = QPushButton("运行")
        self.run_btn.clicked.connect(self._on_run)
        self.judge_btn = QPushButton("评测")
        self.judge_btn.clicked.connect(self._on_judge)
        self.answer_btn = QPushButton("查看答案")
        self.answer_btn.clicked.connect(self._on_show_answer)
        self.reset_btn = QPushButton("重置代码")
        self.reset_btn.clicked.connect(self._on_reset_code)
        self.hide_errors_btn = QPushButton()
        self.hide_errors_btn.setCheckable(True)
        self.hide_errors_btn.setChecked(self._hide_errors)
        self.hide_errors_btn.setToolTip(
            "开启后，运行/评测输出不显示 stderr、traceback 等报错详情"
        )
        self.hide_errors_btn.toggled.connect(self._on_hide_errors_toggled)
        self._sync_hide_errors_btn_label()
        for b in (
            self.run_btn,
            self.judge_btn,
            self.answer_btn,
            self.reset_btn,
            self.hide_errors_btn,
        ):
            b.setStyleSheet(f"font-size: {BASE_POINT}pt; padding: 4px 10px;")
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        right_layout.addLayout(btn_row)

        self.editor = CodeEditor()
        mono = QFont("Consolas")
        if not mono.exactMatch():
            mono = QFont("Courier New")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(EDITOR_POINT)
        self.editor.setFont(mono)
        self.editor.setPlaceholderText("# 在此编写代码…（自动缓存草稿）")
        self.editor.textChanged.connect(self._on_editor_text_changed)
        right_layout.addWidget(self.editor, stretch=3)
        # Install after both note_edit and editor exist (FocusOut during
        # construction must not hit eventFilter before attributes are set).
        self.note_edit.installEventFilter(self)
        self.editor.installEventFilter(self)

        out_label = QLabel("输出")
        out_label.setStyleSheet(f"font-size: {BASE_POINT}pt;")
        right_layout.addWidget(out_label)
        self.output = QPlainTextEdit()
        self.output.setFont(mono)
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("运行 / 评测结果将显示在这里")
        right_layout.addWidget(self.output, stretch=2)

        main_split.addWidget(right)
        main_split.setStretchFactor(0, 1)
        main_split.setStretchFactor(1, 1)
        main_split.setSizes([560, 560])

        toolbar = QToolBar("导航")
        toolbar.setMovable(False)
        toolbar.setStyleSheet(f"font-size: {BASE_POINT}pt;")
        self.addToolBar(toolbar)

        self.prev_action = QAction("上一题", self)
        self.prev_action.setShortcut(QKeySequence(Qt.Key.Key_Left))
        self.prev_action.triggered.connect(self._prev_card)
        toolbar.addAction(self.prev_action)

        self.next_action = QAction("下一题", self)
        self.next_action.setShortcut(QKeySequence(Qt.Key.Key_Right))
        self.next_action.triggered.connect(self._next_card)
        toolbar.addAction(self.next_action)

        toolbar.addSeparator()
        import_file = QAction("导入文件…", self)
        import_file.triggered.connect(self._import_file)
        toolbar.addAction(import_file)
        import_dir = QAction("导入文件夹…", self)
        import_dir.triggered.connect(self._import_folder)
        toolbar.addAction(import_dir)

        self.status = QStatusBar()
        self.status.setStyleSheet(f"font-size: {BASE_POINT}pt;")
        self.setStatusBar(self.status)
        self.runtime_label = QLabel("")
        self.runtime_label.setStyleSheet(
            f"color: #444; padding-right: 8px; font-size: {BASE_POINT}pt;"
        )
        self.status.addPermanentWidget(self.runtime_label)
        self.status.showMessage("就绪 — 请导入题目 Markdown")

    def _build_menu(self) -> None:
        menu = self.menuBar()
        menu.setStyleSheet(f"font-size: {BASE_POINT}pt;")
        file_menu = menu.addMenu("文件")
        act_file = QAction("导入 Markdown 文件…", self)
        act_file.setShortcut(QKeySequence.StandardKey.Open)
        act_file.triggered.connect(self._import_file)
        file_menu.addAction(act_file)
        act_dir = QAction("导入文件夹…", self)
        act_dir.triggered.connect(self._import_folder)
        file_menu.addAction(act_dir)
        file_menu.addSeparator()
        act_quit = QAction("退出", self)
        act_quit.setShortcut(QKeySequence.StandardKey.Quit)
        act_quit.triggered.connect(self.close)
        file_menu.addAction(act_quit)

        nav_menu = menu.addMenu("导航")
        nav_menu.addAction(self.prev_action)
        nav_menu.addAction(self.next_action)

        mark_menu = menu.addMenu("标注")
        for i, key in enumerate(COLOR_KEYS, start=1):
            act = QAction(f"F{i}  {COLOR_LABELS[key]}", self)
            act.setShortcut(QKeySequence(getattr(Qt.Key, f"Key_F{i}")))
            act.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
            act.triggered.connect(lambda _checked=False, c=key: self._set_current_mark(c))
            mark_menu.addAction(act)
        mark_menu.addSeparator()
        act_clear = QAction("清除标注", self)
        act_clear.triggered.connect(lambda: self._set_current_mark(None))
        mark_menu.addAction(act_clear)

        help_menu = menu.addMenu("帮助")
        act_py = QAction("选择 Python 版本…", self)
        act_py.triggered.connect(self._on_choose_python)
        help_menu.addAction(act_py)
        act_setup = QAction("配置 / 刷新运行环境…", self)
        act_setup.triggered.connect(self._on_setup_runtime)
        help_menu.addAction(act_setup)
        act_runtime = QAction("运行环境说明…", self)
        act_runtime.triggered.connect(self._show_runtime_help)
        help_menu.addAction(act_runtime)
        about = QAction("关于", self)
        about.triggered.connect(self._show_about)
        help_menu.addAction(about)

    def _refresh_runtime_status(self) -> None:
        self.runtime_label.setText(runtime_status_text())

    def _ensure_runtime(self) -> bool:
        if resolve_runtime_python() is not None:
            return True
        QMessageBox.warning(self, "运行环境未就绪", missing_runtime_message())
        self._refresh_runtime_status()
        return False

    # ----- Color marks -----

    def _mark_for(self, card: Card) -> str | None:
        return self._user_data.get_mark(card.id)

    def _set_current_mark(self, color: str | None) -> None:
        card = self._current_card()
        if not card:
            return
        self._user_data.set_mark(card.id, color)
        self._apply_list_item_style(self.index)
        label = COLOR_LABELS.get(color or "", "无")
        self.status.showMessage(f"标注：{label}  —  {card.display_title}")

    def _apply_list_item_style(self, row: int) -> None:
        if not (0 <= row < len(self.cards)):
            return
        item = self.card_list.item(row)
        if item is None:
            return
        card = self.cards[row]
        mark = self._mark_for(card)
        kind = "OJ" if card.type == CardType.OJ else "LIB"
        shown = card.display_title
        if mark and mark in COLOR_STYLES:
            accent, tint = COLOR_STYLES[mark]
            item.setText(f"● [{kind}] {shown}")
            item.setBackground(QBrush(QColor(tint)))
            item.setForeground(QBrush(QColor("#222222")))
            item.setData(Qt.ItemDataRole.UserRole + 1, mark)
            # Store accent for accessibility / future use
            item.setData(Qt.ItemDataRole.UserRole + 2, accent)
        else:
            item.setText(f"[{kind}] {shown}")
            item.setBackground(QBrush())
            item.setForeground(QBrush())
            item.setData(Qt.ItemDataRole.UserRole + 1, None)
            item.setData(Qt.ItemDataRole.UserRole + 2, None)
        item.setToolTip(shown)

    def _build_mark_menu(self, menu: QMenu) -> None:
        for i, key in enumerate(COLOR_KEYS, start=1):
            accent, _ = COLOR_STYLES[key]
            act = menu.addAction(f"F{i}  {COLOR_LABELS[key]}")
            act.triggered.connect(lambda _checked=False, c=key: self._set_current_mark(c))
            # Visual hint via icon color is optional; text is enough
            _ = accent
        menu.addSeparator()
        clear = menu.addAction("清除标注")
        clear.triggered.connect(lambda: self._set_current_mark(None))

    def _on_list_context_menu(self, pos) -> None:  # noqa: ANN001
        item = self.card_list.itemAt(pos)
        if item is not None:
            row = self.card_list.row(item)
            if 0 <= row < len(self.cards):
                self._set_index(row)
        if not self._current_card():
            return
        menu = QMenu(self)
        menu.setStyleSheet(f"font-size: {BASE_POINT}pt;")
        self._build_mark_menu(menu)
        menu.exec(self.card_list.mapToGlobal(pos))

    def _on_prompt_context_menu(self, pos) -> None:  # noqa: ANN001
        if not self._current_card():
            return
        menu = QMenu(self)
        menu.setStyleSheet(f"font-size: {BASE_POINT}pt;")
        self._build_mark_menu(menu)
        menu.exec(self.prompt_view.mapToGlobal(pos))

    # ----- Notes -----

    def _on_note_text_changed(self) -> None:
        if self._note_card_id is None:
            return
        self._note_timer.start()

    def _flush_note(self) -> None:
        if self._note_card_id is None:
            return
        self._user_data.set_note(self._note_card_id, serialize_note(self.note_edit))

    def _load_note_for(self, card: Card | None) -> None:
        self._note_timer.stop()
        if self._note_card_id is not None:
            # Persist previous card before switching
            self._user_data.set_note(self._note_card_id, serialize_note(self.note_edit))
        if card is None:
            self._note_card_id = None
            self.note_edit.set_card_id(None)
            self.note_edit.blockSignals(True)
            self.note_edit.clear()
            self.note_edit.blockSignals(False)
            self.note_edit.setEnabled(False)
            return
        self._note_card_id = card.id
        self.note_edit.set_card_id(card.id)
        self.note_edit.blockSignals(True)
        self.note_edit.load_note(self._user_data.get_note(card.id))
        self.note_edit.blockSignals(False)
        self.note_edit.setEnabled(True)

    # ----- Editor drafts -----

    def _on_editor_text_changed(self) -> None:
        if self._loading_editor or self._draft_card_id is None:
            return
        self._draft_timer.start()

    def _flush_draft(self) -> None:
        if self._draft_card_id is None:
            return
        self._user_data.set_draft(self._draft_card_id, self.editor.toPlainText())

    def _load_editor_for(self, card: Card | None) -> None:
        """Persist previous draft, then restore draft or starter for card."""
        self._draft_timer.stop()
        if self._draft_card_id is not None:
            self._user_data.set_draft(self._draft_card_id, self.editor.toPlainText())
        if card is None:
            self._draft_card_id = None
            self._loading_editor = True
            self.editor.clear()
            self._loading_editor = False
            return
        self._draft_card_id = card.id
        draft = self._user_data.get_draft(card.id)
        starter = self._editor_starter(card)
        text = draft if draft is not None else starter
        self._loading_editor = True
        self.editor.setPlainText(text)
        self._loading_editor = False
        self._user_data.set_last_card_id(card.id)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        note = getattr(self, "note_edit", None)
        editor = getattr(self, "editor", None)
        if note is None or editor is None:
            return False
        note_source = getattr(note, "source", None)
        if obj in (note, note_source) and event.type() == QEvent.Type.FocusOut:
            self._flush_note()
        if obj is editor and event.type() == QEvent.Type.FocusOut:
            self._flush_draft()
        return super().eventFilter(obj, event)

    def closeEvent(self, event) -> None:  # noqa: ANN001, N802
        self._flush_note()
        self._flush_draft()
        card = self._current_card()
        if card is not None:
            self._user_data.set_last_card_id(card.id)
        super().closeEvent(event)

    # ----- Import / navigation -----

    def _import_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入 Markdown 题目",
            "",
            "Markdown (*.md);;All files (*)",
        )
        if path:
            self._load_path(Path(path))

    def _import_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "导入题目文件夹")
        if path:
            self._load_path(Path(path))

    def load_path(self, path: Path) -> None:
        """Public entry for CLI / tests."""
        self._load_path(Path(path))

    def _load_path(self, path: Path) -> None:
        try:
            cards = load_cards_from_path(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "导入失败", str(exc))
            return
        if not cards:
            QMessageBox.warning(self, "导入", "未找到有效的 .md 题目。")
            return
        self._flush_note()
        self._flush_draft()
        self.cards = cards
        self._rebuild_list()
        self._user_data.set_last_deck_path(str(path.resolve()))
        start = 0
        last_id = self._user_data.get_last_card_id()
        if last_id:
            for i, c in enumerate(cards):
                if c.id == last_id:
                    start = i
                    break
        self._set_index(start)
        self.status.showMessage(f"已导入 {len(cards)} 题 — {path}")

    def _rebuild_list(self) -> None:
        self.card_list.blockSignals(True)
        self.card_list.clear()
        for i, card in enumerate(self.cards):
            kind = "OJ" if card.type == CardType.OJ else "LIB"
            item = QListWidgetItem(f"[{kind}] {card.display_title}")
            item.setToolTip(card.display_title)
            self.card_list.addItem(item)
            self._apply_list_item_style(i)
        self.card_list.blockSignals(False)

    def _on_list_row_changed(self, row: int) -> None:
        if 0 <= row < len(self.cards):
            self._set_index(row)

    def _set_index(self, index: int) -> None:
        if not self.cards:
            self.index = -1
            self._clear_card_view()
            self._update_nav_state()
            return
        self.index = max(0, min(index, len(self.cards) - 1))
        self._answer_revealed = False
        self.card_list.blockSignals(True)
        self.card_list.setCurrentRow(self.index)
        self.card_list.blockSignals(False)
        self._show_card(self.cards[self.index])
        self._update_nav_state()

    def _prev_card(self) -> None:
        if self.index > 0:
            self._set_index(self.index - 1)

    def _next_card(self) -> None:
        if self.index + 1 < len(self.cards):
            self._set_index(self.index + 1)

    def _update_nav_state(self) -> None:
        has = bool(self.cards)
        busy = bool(getattr(self, "_code_busy", False))
        self.prev_action.setEnabled(has and self.index > 0)
        self.next_action.setEnabled(has and self.index + 1 < len(self.cards))
        self.run_btn.setEnabled(has and not busy)
        self.reset_btn.setEnabled(has)
        card = self.cards[self.index] if has and self.index >= 0 else None
        self.judge_btn.setEnabled(
            bool(card and card.type == CardType.OJ and card.tests) and not busy
        )
        self.answer_btn.setEnabled(bool(card))
        if card and card.type == CardType.OJ:
            self.judge_btn.setVisible(True)
            self.answer_btn.setText("查看参考答案")
        elif card:
            self.judge_btn.setVisible(False)
            self.answer_btn.setText("查看答案")
        else:
            self.judge_btn.setVisible(True)

    def _clear_card_view(self) -> None:
        self.title_label.setText("请导入 Markdown 题目")
        self.title_label.setToolTip("")
        self.meta_label.setText("")
        self.prompt_view.clear()
        self.output.clear()
        self._load_note_for(None)
        self._load_editor_for(None)

    def _show_card(self, card: Card) -> None:
        self.title_label.setText(card.display_title)
        self.title_label.setToolTip(card.display_title)
        tags = ", ".join(card.tags) if card.tags else "—"
        kind = "OJ 编程题" if card.type == CardType.OJ else "库 / API 练习"
        self.meta_label.setText(f"{kind}  ·  id: {card.id}  ·  tags: {tags}")
        self.prompt_view.setHtml(self._render_prompt_html(card))
        self.output.clear()
        self._load_note_for(card)
        self._load_editor_for(card)
        n = len(self.cards)
        self.status.showMessage(f"{self.index + 1}/{n}  {card.display_title}")

    def _default_starter(self, card: Card) -> str:
        if card.type == CardType.OJ:
            return "# 从标准输入读取，向标准输出打印结果\nimport sys\n\n"
        return "# 在此练习库 / API 用法\n"

    def _editor_starter(self, card: Card) -> str:
        """Starter shown when there is no draft.

        Homework cards (id ``hw-*``) intentionally ship empty ``## 初始代码``.
        Do not fall through to ``_default_starter`` (import sys / lib hint),
        or reset/open would re-fill stubs after a blank clear.
        """
        if card.starter:
            return card.starter
        if card.id.startswith("hw-"):
            return ""
        return self._default_starter(card)

    def _render_prompt_html(self, card: Card) -> str:
        parts: list[str] = []
        if card.prompt_md:
            parts.append(card.prompt_md)
        if card.input_spec:
            parts.append("## 输入说明\n" + card.input_spec)
        if card.output_spec:
            parts.append("## 输出说明\n" + card.output_spec)
        if card.type == CardType.OJ and card.tests:
            parts.append(f"## 测试点\n共 {len(card.tests)} 组（点击「评测」自动判定）")
        body = "\n\n".join(parts) if parts else "_（无题目正文）_"
        if md_lib is not None:
            html = md_lib.markdown(body, extensions=["fenced_code", "tables"])
        else:
            escaped = (
                body.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            )
            html = f"<pre>{escaped}</pre>"
        return (
            "<style>"
            f"body{{font-family:Segoe UI,Microsoft YaHei,sans-serif;font-size:{PROMPT_CSS_PX}px;line-height:1.45;}}"
            "pre,code{font-family:Consolas,Courier New,monospace;}"
            f"pre{{background:#f5f5f5;padding:8px;border-radius:4px;font-size:{PROMPT_CSS_PX - 1}px;}}"
            "</style>"
            + html
        )

    # ----- Run / Judge / Answer -----

    def _current_card(self) -> Card | None:
        if 0 <= self.index < len(self.cards):
            return self.cards[self.index]
        return None

    def _set_code_busy(self, busy: bool) -> None:
        self._code_busy = busy
        self.run_btn.setEnabled(not busy and self._current_card() is not None)
        card = self._current_card()
        can_judge = (
            not busy
            and card is not None
            and card.type == CardType.OJ
            and bool(card.tests)
        )
        self.judge_btn.setEnabled(can_judge)
        if busy:
            self.status.showMessage("正在运行…（界面可继续操作）")

    def _sync_hide_errors_btn_label(self) -> None:
        # Label reflects current state: ON → 隐藏报错, OFF → 显示报错
        if self._hide_errors:
            self.hide_errors_btn.setText("隐藏报错")
        else:
            self.hide_errors_btn.setText("显示报错")

    def _on_hide_errors_toggled(self, checked: bool) -> None:
        self._hide_errors = bool(checked)
        self._ui_settings.setValue("hide_errors", self._hide_errors)
        self._sync_hide_errors_btn_label()
        self.status.showMessage(
            "已开启：输出不显示报错详情"
            if self._hide_errors
            else "已关闭：输出显示完整报错"
        )

    def _on_run_chunk(self, text: str, stream: str) -> None:
        if stream == "stdout":
            self._run_stream_stdout.append(text)
        elif stream == "stderr":
            self._run_stream_stderr.append(text)
        else:
            return
        parts = list(self._run_live_prefixes)
        out = "".join(self._run_stream_stdout)
        err = "".join(self._run_stream_stderr)
        if out:
            parts.append(out.rstrip("\n") if not self._code_busy else out)
        if err and not self._hide_errors:
            parts.append("--- stderr ---")
            parts.append(err if self._code_busy else err.rstrip("\n"))
        # hide-errors ON: never surface stderr /「运行失败」during stream
        self.output.setPlainText("\n".join(parts) if parts else "…")

    def _format_run_output(
        self, result: RunResult, prefixes: list[str]
    ) -> str:
        chunks = list(prefixes)
        hide = self._hide_errors
        ui_keep = result.error or ""
        keep_ui_error = (
            "运行环境未就绪" in ui_keep
            or ui_keep == "代码为空"
        )
        if hide:
            # No failure reasons: no「运行失败」, stderr, timeout text, EOF tip.
            if result.stdout:
                chunks.append(result.stdout.rstrip("\n"))
            if keep_ui_error:
                chunks.append(ui_keep)
        else:
            if result.timed_out:
                chunks.append(result.error)
            elif result.error:
                chunks.append(result.error)
            if result.stdout:
                chunks.append(result.stdout.rstrip("\n"))
            if result.stderr:
                chunks.append("--- stderr ---")
                chunks.append(result.stderr.rstrip("\n"))
                if "EOFError" in result.stderr:
                    chunks.append(
                        "\n提示：发生 EOFError 通常是因为程序在等输入。"
                        "OJ 题请用「评测」；「运行」现在会自动喂测试点 1。"
                    )
            if result.returncode != 0 and not result.timed_out:
                chunks.append(f"[exit code {result.returncode}]")
        if len(chunks) == 1 and chunks[0].startswith("【"):
            chunks.append("(无输出)")
        elif not chunks:
            chunks.append("(无输出)")
        return "\n".join(chunks)

    def _on_run_finished(self, result: object, prefixes: object) -> None:
        prefix_list = list(prefixes) if isinstance(prefixes, list) else []
        assert isinstance(result, RunResult)
        self.output.setPlainText(self._format_run_output(result, prefix_list))
        self._set_code_busy(False)
        if result.timed_out:
            self.status.showMessage(result.error or "超时")
        elif result.ok:
            self.status.showMessage("运行完成")
        else:
            self.status.showMessage("运行结束（有错误）")

    def _on_judge_finished(self, report: object) -> None:
        assert isinstance(report, JudgeReport)
        self.output.setPlainText(
            format_judge_report(report, hide_errors=self._hide_errors)
        )
        self._set_code_busy(False)
        if report.all_passed:
            self.status.showMessage(
                f"全部通过！({report.passed_count}/{report.total})"
            )
            QMessageBox.information(
                self,
                "评测通过",
                f"全部通过！({report.passed_count}/{report.total})\n\n"
                "说明：评测比较的是程序输出，不是和参考答案源码逐字相同。"
                "空格、注释差异不影响结果。",
            )
        else:
            self.status.showMessage(
                f"未通过 ({report.passed_count}/{report.total})"
            )
            if self._hide_errors:
                # Score only — no pointer to stderr / 期望 / 实际 details.
                body = f"未通过 ({report.passed_count}/{report.total})"
            else:
                body = (
                    f"未通过 ({report.passed_count}/{report.total})\n\n"
                    "详情见下方「输出」面板（含期望/实际或报错）。\n"
                    "评测比较的是运行输出，不是源码是否与参考答案一模一样。"
                )
            QMessageBox.warning(self, "评测未通过", body)

    def _on_run(self) -> None:
        card = self._current_card()
        if not card:
            return
        if self._code_busy or self._code_worker.isRunning():
            return
        if not self._ensure_runtime():
            return
        code = self.editor.toPlainText()
        chunks: list[str] = []
        stdin_data = ""
        # OJ cards need stdin; empty input makes input()/eval(input()) raise EOFError
        # and looks like "code is wrong" even when the answer is correct.
        if card.type == CardType.OJ and card.tests:
            stdin_data = card.tests[0].stdin
            preview = stdin_data if len(stdin_data) <= 80 else stdin_data[:77] + "..."
            chunks.append(
                f"【试跑】已使用测试点 1 的输入：{preview!r}\n"
                "正式对全部测试点请点「评测」。\n"
            )
        elif card.type == CardType.OJ:
            chunks.append(
                "【提示】本题是 OJ，但没有测试点输入；"
                "若代码里有 input()，试跑可能因 EOF 失败。请点「评测」。\n"
            )
        gui = looks_like_gui(code, card.tags)
        timeout = card.timeout_sec
        # 所有 LIB（numpy / pandas / matplotlib / Pillow / jieba 等）都不走 OJ 的 2 秒
        if card.type == CardType.LIB:
            timeout = max(timeout, LIB_RUN_TIMEOUT_SEC)

        self._run_live_prefixes = list(chunks)
        self._run_stream_stdout = []
        self._run_stream_stderr = []
        self.output.setPlainText("\n".join(chunks + ["…运行中…"]) if chunks else "…运行中…")
        self._code_worker.configure_run(
            code=code,
            stdin_data=stdin_data,
            timeout=timeout,
            prefixes=chunks,
            gui=gui,
        )
        self._set_code_busy(True)
        self._code_worker.start()

    def _on_judge(self) -> None:
        card = self._current_card()
        if not card or card.type != CardType.OJ:
            return
        if self._code_busy or self._code_worker.isRunning():
            return
        if not self._ensure_runtime():
            return
        if not card.tests:
            QMessageBox.information(self, "评测", "本题没有测试点。")
            return
        code = self.editor.toPlainText()
        self.output.setPlainText("…评测中…")
        self._code_worker.configure_judge(card, code)
        self._set_code_busy(True)
        self._code_worker.start()

    def _on_show_answer(self) -> None:
        card = self._current_card()
        if not card:
            return
        if not card.answer.strip():
            QMessageBox.information(self, "答案", "本题未提供参考答案。")
            return
        if not self._answer_revealed:
            reply = QMessageBox.question(
                self,
                "查看答案",
                "确定要查看参考答案吗？建议先自行尝试。\n"
                "确认后将用参考答案替换编辑器中的代码（不会追加）。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            self._answer_revealed = True

        # Replace editor contents (never append to existing draft/code).
        self._draft_timer.stop()
        self._loading_editor = True
        self.editor.setPlainText(card.answer)
        self._loading_editor = False
        self._user_data.set_draft(card.id, card.answer)
        self.output.setPlainText("===== 参考答案已填入编辑器（已替换原内容）=====")

    def _on_reset_code(self) -> None:
        card = self._current_card()
        if not card:
            return
        self._draft_timer.stop()
        starter = self._editor_starter(card)
        self._loading_editor = True
        self.editor.setPlainText(starter)
        self._loading_editor = False
        # Keep an explicit empty draft for homework so a later load cannot
        # treat a missing key as "use default starter" on older builds.
        if card.id.startswith("hw-") and not starter:
            self._user_data.set_draft(card.id, "")
        else:
            self._user_data.clear_draft(card.id)
        self.output.clear()

    def _on_choose_python(self) -> None:
        dlg = PythonVersionDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        selected = dlg.selected_python()
        if selected is None:
            QMessageBox.warning(
                self,
                "未选择",
                "没有可用的 Python。\n请安装 3.10+ 或浏览到本机 python.exe。",
            )
            return
        self._apply_python_and_setup(selected, recreate=True)

    def _apply_python_and_setup(
        self,
        selected: DetectedPython,
        *,
        recreate: bool = False,
    ) -> None:
        self.status.showMessage(
            f"正在用 Python {selected.version_full} 配置运行环境…"
        )
        QApplication.processEvents()
        try:
            exe = setup_runtime(
                python_bootstrap=str(selected.path),
                preferred_version=selected.version,
                recreate=recreate,
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "配置失败", str(exc))
            self._refresh_runtime_status()
            return
        self._refresh_runtime_status()
        QMessageBox.information(
            self,
            "配置完成",
            f"已选择 Python {selected.version_full}\n"
            f"运行环境：\n{exe}\n\n"
            f"预装：{curated_packages_summary()}\n\n"
            "选择已保存，下次启动会沿用该版本。",
        )
        self.status.showMessage(
            f"运行环境已就绪（Python {selected.version_full}）"
        )

    def _on_setup_runtime(self) -> None:
        pref = load_python_preference()
        ver = pref.get("version_full") or pref.get("version") or ""
        ver_hint = f"\n当前选择：Python {ver}\n" if ver else "\n"
        reply = QMessageBox.question(
            self,
            "配置运行环境",
            "将按已选 Python 版本创建/刷新 sidecar 虚拟环境，"
            "并安装课程库（numpy 等）。\n"
            f"{ver_hint}\n"
            "若尚未选择版本，可先打开「帮助 → 选择 Python 版本」。\n"
            "需要本机已安装对应 Python（打包后首次配置时）。\n\n"
            "继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        # If no preference yet, open picker first
        if not pref.get("bootstrap_python"):
            self._on_choose_python()
            return

        self.status.showMessage("正在配置运行环境，请稍候…")
        QApplication.processEvents()
        try:
            exe = setup_runtime(recreate=False)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "配置失败", str(exc))
            self._refresh_runtime_status()
            return
        self._refresh_runtime_status()
        QMessageBox.information(
            self,
            "配置完成",
            f"运行环境已就绪：\n{exe}\n\n预装：{curated_packages_summary()}",
        )
        self.status.showMessage("运行环境已就绪")

    def _show_runtime_help(self) -> None:
        ready = resolve_runtime_python() is not None
        state = "已就绪" if ready else "未配置"
        pref = load_python_preference()
        ver = pref.get("version_full") or pref.get("version") or "（未选择）"
        boot = pref.get("bootstrap_python") or "（未选择）"
        QMessageBox.information(
            self,
            "运行环境说明",
            "题目「运行 / 评测」使用应用目录下的固定 sidecar 环境\n"
            "（runtime\\venv-X.Y），OJ 与库练习共用同一解释器。\n\n"
            f"当前状态：{state}\n"
            f"已选 Python：{ver}\n"
            f"引导解释器：{boot}\n"
            f"预装库：{curated_packages_summary()}\n\n"
            "配置方式：\n"
            "  · 帮助 → 选择 Python 版本…（检测本机 / 浏览 python.exe）\n"
            "  · 帮助 → 配置 / 刷新运行环境\n"
            "  · 开发模式：scripts\\setup_runtime.bat\n\n"
            "打包版：runtime 在 .exe 同目录；选择会写入\n"
            "runtime\\python-choice.json，下次启动沿用。\n\n"
            "注意：这仍是本机本地执行，不是远程 OJ / Docker 沙箱。",
        )
        self._refresh_runtime_status()

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "关于",
            "Python 复习卡片\n\n"
            "导入 Markdown 题目，左侧看题，右侧写代码。\n"
            "支持 OJ 评测与库用法练习。\n"
            "F1–F5 颜色标注；注解支持 Typora 风格 Markdown"
            "（工具栏/快捷键、/ 插入、分栏预览、图片缩放）。\n"
            "编辑器未完成代码会自动缓存，崩溃或下次打开可恢复。\n"
            "用户代码在 sidecar 固定环境中执行（可选手动选择 Python 版本）。\n"
            "MVP · PySide6",
        )


def run_app(initial_path: Path | None = None) -> int:
    import sys

    app = QApplication.instance() or QApplication(sys.argv)
    app.setOrganizationName("PythonReviewCards")
    app.setApplicationName("Python 复习卡片")
    # App-wide base font bump (menus, dialogs, status inherit)
    base = app.font()
    if base.pointSize() > 0:
        base.setPointSize(max(base.pointSize(), BASE_POINT))
    else:
        base.setPointSize(BASE_POINT)
    app.setFont(base)
    window = MainWindow()
    window.show()
    path = initial_path
    if path is None:
        # Relaunch: restore last deck if still present
        last = window._user_data.get_last_deck_path()
        if last and Path(last).exists():
            path = Path(last)
    if path is not None:
        window.load_path(Path(path))
    return app.exec()
