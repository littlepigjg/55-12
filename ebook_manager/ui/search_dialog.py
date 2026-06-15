from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton,
    QLabel, QProgressBar, QScrollArea, QWidget, QCheckBox,
    QGroupBox, QFormLayout, QTextEdit, QSplitter, QFrame,
    QSizePolicy, QToolButton, QGraphicsDropShadowEffect, QMessageBox
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QSize, QPropertyAnimation, QEasingCurve, QTimer
from PyQt6.QtGui import QPixmap, QFont, QColor, QPalette, QIcon

from ..network.manager import (
    NetworkSourceManager, SearchResult, META_FIELDS, FIELD_LABELS
)
from ..models import BookMeta


SOURCE_ICONS = {
    "douban": "🟢",
    "openlibrary": "📚",
}

SOURCE_NAMES = {
    "douban": "豆瓣读书",
    "openlibrary": "OpenLibrary",
}


def _get_diff_style(old_val, new_val):
    if not old_val and new_val:
        return "color: #2e7d32; font-weight: bold;"
    if old_val and new_val and str(old_val) != str(new_val):
        return "color: #1565c0; font-weight: bold;"
    return "color: #555;"


class _CoverLoader(QThread):
    loaded = pyqtSignal(str, QPixmap)

    def __init__(self, url: str, key: str):
        super().__init__()
        self._url = url
        self._key = key

    def run(self):
        if not self._url:
            return
        try:
            import requests
            from PyQt6.QtCore import QByteArray
            resp = requests.get(self._url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code == 200:
                pix = QPixmap()
                pix.loadFromData(QByteArray(resp.content))
                if not pix.isNull():
                    self.loaded.emit(self._key, pix)
        except Exception:
            pass


class _SearchWorker(QThread):
    done = pyqtSignal(list)
    progress = pyqtSignal(str)

    def __init__(self, mgr: NetworkSourceManager, query: str, book_meta: dict, is_isbn: bool = False):
        super().__init__()
        self._mgr = mgr
        self._query = query
        self._book_meta = book_meta
        self._is_isbn = is_isbn

    def run(self):
        try:
            if self._is_isbn:
                self.progress.emit("正在通过 ISBN 搜索...")
                result = self._mgr.search_by_isbn(self._query, book_meta=self._book_meta)
                if result:
                    self.done.emit([result])
                else:
                    self.done.emit([])
            else:
                self.progress.emit("正在搜索豆瓣...")
                results = self._mgr.search(
                    self._query,
                    book_meta=self._book_meta,
                    max_results=5,
                    use_cache=True,
                )
                self.done.emit(results)
        except Exception as e:
            self.done.emit([])


class ResultCard(QFrame):
    field_toggled = pyqtSignal(object, str, bool)
    expand_toggled = pyqtSignal(object, bool)
    recommend_requested = pyqtSignal(object)
    select_all_requested = pyqtSignal(object, bool)

    def __init__(self, result: SearchResult, book_meta: dict, parent=None):
        super().__init__(parent)
        self._result = result
        self._book_meta = book_meta
        self._expanded = False
        self._cover_loader = None
        self._field_checkboxes: dict = {}
        self._init_ui()

    def _init_ui(self):
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet("""
            ResultCard {
                background: white;
                border: 1px solid #e0e0e0;
                border-radius: 8px;
            }
            ResultCard:hover {
                border-color: #4a9eff;
            }
        """)
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(10)
        shadow.setColor(QColor(0, 0, 0, 15))
        shadow.setOffset(0, 2)
        self.setGraphicsEffect(shadow)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(12)

        self.cover_label = QLabel()
        self.cover_label.setFixedSize(72, 96)
        self.cover_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover_label.setStyleSheet("""
            QLabel {
                background: #f5f5f5;
                border: 1px solid #ddd;
                border-radius: 4px;
                color: #aaa;
                font-size: 11px;
            }
        """)
        self.cover_label.setText("无封面")
        header.addWidget(self.cover_label)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(4)

        title_row = QHBoxLayout()
        icon = SOURCE_ICONS.get(self._result.source, "📖")
        src_name = SOURCE_NAMES.get(self._result.source, self._result.source)
        title_label = QLabel(f"{icon} {self._result.title or '(无书名)'}")
        title_label.setFont(QFont("", 11, QFont.Weight.Bold))
        title_label.setWordWrap(True)
        title_row.addWidget(title_label, 1)
        info_layout.addLayout(title_row)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(10)
        if self._result.author:
            auth_lbl = QLabel(f"✍️ {self._result.author}")
            auth_lbl.setStyleSheet("color: #555; font-size: 12px;")
            meta_row.addWidget(auth_lbl)
        if self._result.rating:
            rate_lbl = QLabel(f"⭐ {self._result.rating}")
            rate_lbl.setStyleSheet("color: #f57c00; font-size: 12px; font-weight: bold;")
            meta_row.addWidget(rate_lbl)
        meta_row.addStretch()
        info_layout.addLayout(meta_row)

        src_row = QHBoxLayout()
        src_lbl = QLabel(f"来源: {src_name}")
        src_lbl.setStyleSheet("color: #888; font-size: 11px;")
        src_row.addWidget(src_lbl)
        if self._result.source_url:
            url_lbl = QLabel(f"🔗 <a href=\"{self._result.source_url}\" style=\"color:#4a9eff;font-size:11px;\">查看原页面</a>")
            url_lbl.setOpenExternalLinks(True)
            src_row.addWidget(url_lbl)
        src_row.addStretch()

        conf = self._result.confidence
        conf_pct = int(conf * 100)
        if conf_pct >= 80:
            conf_color = "#2e7d32"
            conf_text = f"高匹配 ({conf_pct}%)"
        elif conf_pct >= 50:
            conf_color = "#f57c00"
            conf_text = f"中匹配 ({conf_pct}%)"
        else:
            conf_color = "#888"
            conf_text = f"低匹配 ({conf_pct}%)"
        conf_lbl = QLabel(f"🎯 {conf_text}")
        conf_lbl.setStyleSheet(f"color: {conf_color}; font-size: 11px; font-weight: bold;")
        src_row.addWidget(conf_lbl)
        info_layout.addLayout(src_row)

        header.addLayout(info_layout, 1)
        layout.addLayout(header)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self.expand_btn = QToolButton()
        self.expand_btn.setText("展开详情 ▼")
        self.expand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.expand_btn.setStyleSheet("""
            QToolButton {
                border: 1px solid #ddd;
                border-radius: 4px;
                padding: 4px 10px;
                background: #fafafa;
                font-size: 12px;
            }
            QToolButton:hover { background: #f0f7ff; border-color: #4a9eff; color: #4a9eff; }
        """)
        self.expand_btn.clicked.connect(self._toggle_expand)
        btn_row.addWidget(self.expand_btn)

        self.select_all_btn = QPushButton("全选字段")
        self.select_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.select_all_btn.setStyleSheet("""
            QPushButton {
                border: 1px solid #ddd;
                border-radius: 4px;
                padding: 4px 10px;
                background: white;
                font-size: 12px;
            }
            QPushButton:hover { background: #f0f7ff; border-color: #4a9eff; color: #4a9eff; }
        """)
        self.select_all_btn.clicked.connect(lambda: self.select_all_requested.emit(self._result, True))
        btn_row.addWidget(self.select_all_btn)

        self.clear_all_btn = QPushButton("清除勾选")
        self.clear_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_all_btn.setStyleSheet("""
            QPushButton {
                border: 1px solid #ddd;
                border-radius: 4px;
                padding: 4px 10px;
                background: white;
                font-size: 12px;
            }
            QPushButton:hover { background: #fff0f0; border-color: #e53935; color: #e53935; }
        """)
        self.clear_all_btn.clicked.connect(lambda: self.select_all_requested.emit(self._result, False))
        btn_row.addWidget(self.clear_all_btn)

        self.recommend_btn = QPushButton("✨ 智能推荐")
        self.recommend_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recommend_btn.setStyleSheet("""
            QPushButton {
                border: 1px solid #ffb74d;
                border-radius: 4px;
                padding: 4px 10px;
                background: #fff8e1;
                font-size: 12px;
                color: #e65100;
                font-weight: bold;
            }
            QPushButton:hover { background: #ffecb3; }
        """)
        self.recommend_btn.clicked.connect(lambda: self.recommend_requested.emit(self._result))
        btn_row.addWidget(self.recommend_btn)

        btn_row.addStretch()
        layout.addLayout(btn_row)

        self.detail_container = QWidget()
        self.detail_layout = QVBoxLayout(self.detail_container)
        self.detail_layout.setContentsMargins(0, 8, 0, 0)
        self.detail_layout.setSpacing(6)
        self.detail_container.setVisible(False)
        layout.addWidget(self.detail_container)

        self._build_field_checkboxes()

        if self._result.cover_url:
            QTimer.singleShot(50, self._load_cover)

    def _load_cover(self):
        self._cover_loader = _CoverLoader(self._result.cover_url, self._result.source_url or self._result.title)
        self._cover_loader.loaded.connect(self._on_cover_loaded)
        self._cover_loader.start()

    def _on_cover_loaded(self, key: str, pixmap: QPixmap):
        scaled = pixmap.scaled(72, 96, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.cover_label.setPixmap(scaled)
        self.cover_label.setText("")

    def _build_field_checkboxes(self):
        for f in META_FIELDS:
            val = self._result.get_field(f)
            if isinstance(val, list):
                val_str = ", ".join(str(v) for v in val)
            else:
                val_str = str(val) if val else ""
            if not val_str:
                continue

            row = QHBoxLayout()
            row.setSpacing(8)

            cb = QCheckBox()
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.stateChanged.connect(lambda state, field=f: self.field_toggled.emit(self._result, field, state == Qt.CheckState.Checked.value))
            self._field_checkboxes[f] = cb
            row.addWidget(cb)

            label_layout = QVBoxLayout()
            label_layout.setSpacing(2)

            name_lbl = QLabel(FIELD_LABELS.get(f, f))
            name_lbl.setStyleSheet("color: #888; font-size: 11px;")
            label_layout.addWidget(name_lbl)

            display = val_str[:120] + ("..." if len(val_str) > 120 else "")
            old_val = self._book_meta.get(f, "")
            if isinstance(old_val, list):
                old_val = ", ".join(str(v) for v in old_val)
            style = _get_diff_style(old_val, val_str)
            val_lbl = QLabel(display)
            val_lbl.setStyleSheet(style)
            val_lbl.setWordWrap(True)
            label_layout.addWidget(val_lbl)

            row.addLayout(label_layout, 1)

            conf_val = self._result.field_confidence.get(f, 0)
            if conf_val > 0:
                conf_pct = int(conf_val * 100)
                if conf_pct >= 80:
                    badge_color = "#c8e6c9"
                    badge_text = "高置信"
                elif conf_pct >= 60:
                    badge_color = "#fff9c4"
                    badge_text = "中置信"
                else:
                    badge_color = "#ffccbc"
                    badge_text = "低置信"
                conf_badge = QLabel(f"{badge_text} {conf_pct}%")
                conf_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
                conf_badge.setFixedHeight(20)
                conf_badge.setStyleSheet(f"""
                    QLabel {{
                        background: {badge_color};
                        border-radius: 10px;
                        padding: 2px 8px;
                        font-size: 10px;
                        color: #444;
                        font-weight: bold;
                    }}
                """)
                row.addWidget(conf_badge)

            self.detail_layout.addLayout(row)

    def _toggle_expand(self):
        self._expanded = not self._expanded
        self.detail_container.setVisible(self._expanded)
        if self._expanded:
            self.expand_btn.setText("收起详情 ▲")
        else:
            self.expand_btn.setText("展开详情 ▼")
        self.expand_toggled.emit(self._result, self._expanded)

    def set_field_checked(self, field: str, checked: bool):
        cb = self._field_checkboxes.get(field)
        if cb:
            cb.blockSignals(True)
            cb.setChecked(checked)
            cb.blockSignals(False)

    def set_all_fields(self, checked: bool):
        for f, cb in self._field_checkboxes.items():
            cb.blockSignals(True)
            cb.setChecked(checked)
            cb.blockSignals(False)

    def get_result(self) -> SearchResult:
        return self._result


class OnlineSearchDialog(QDialog):
    def __init__(self, books: list, source_manager: NetworkSourceManager, parent=None):
        super().__init__(parent)
        self._books = books
        self._source_manager = source_manager
        self._results: list = []
        self._cards: dict = {}
        self._selected_fields: dict = {}
        self._worker = None
        self._cover_loaders: list = []

        if self._books:
            self._book_meta = self._books[0].to_dict()
        else:
            self._book_meta = {}

        self.setWindowTitle("在线搜索元数据 - 对比预览")
        self.setMinimumSize(1200, 750)
        self.resize(1300, 800)
        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(10)

        search_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("输入书名或ISBN搜索...")
        if self._books:
            first = self._books[0]
            if first.isbn:
                self.search_edit.setText(first.isbn)
            else:
                self.search_edit.setText(first.title)
        self.search_edit.setStyleSheet("""
            QLineEdit {
                padding: 8px 12px;
                border: 1px solid #ddd;
                border-radius: 6px;
                font-size: 13px;
            }
            QLineEdit:focus { border-color: #4a9eff; }
        """)
        self.search_edit.returnPressed.connect(self._do_search)
        search_row.addWidget(self.search_edit, 1)

        self.search_btn = QPushButton("🔍 搜索")
        self.search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_btn.setStyleSheet("""
            QPushButton {
                background: #4a9eff;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 8px 20px;
                font-weight: bold;
                font-size: 13px;
            }
            QPushButton:hover { background: #3d8be0; }
            QPushButton:disabled { background: #b0bec5; }
        """)
        self.search_btn.clicked.connect(self._do_search)
        search_row.addWidget(self.search_btn)

        self.isbn_search_btn = QPushButton("📖 ISBN搜索")
        self.isbn_search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.isbn_search_btn.setStyleSheet("""
            QPushButton {
                background: white;
                border: 1px solid #ddd;
                border-radius: 6px;
                padding: 8px 16px;
                font-size: 13px;
            }
            QPushButton:hover { background: #f0f7ff; border-color: #4a9eff; color: #4a9eff; }
        """)
        self.isbn_search_btn.clicked.connect(self._do_isbn_search)
        search_row.addWidget(self.isbn_search_btn)

        main_layout.addLayout(search_row)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setRange(0, 0)
        self.progress.setStyleSheet("""
            QProgressBar {
                border: none;
                border-radius: 4px;
                background: #e3f2fd;
                text-align: center;
                height: 8px;
            }
            QProgressBar::chunk {
                background: #4a9eff;
                border-radius: 4px;
            }
        """)
        main_layout.addWidget(self.progress)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #888; font-size: 12px;")
        main_layout.addWidget(self.status_label)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_container = QWidget()
        left_layout = QVBoxLayout(left_container)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(10)

        current_group = QGroupBox("📄 当前书籍元数据")
        current_group.setStyleSheet("""
            QGroupBox {
                font-weight: bold;
                border: 1px solid #ddd;
                border-radius: 8px;
                margin-top: 8px;
                padding-top: 16px;
                background: white;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 6px;
                color: #333;
            }
        """)
        current_form = QFormLayout(current_group)
        current_form.setSpacing(8)
        self._current_fields: dict = {}
        for f in META_FIELDS:
            lbl = QLabel(f"{FIELD_LABELS.get(f, f)}:")
            lbl.setStyleSheet("color: #666; font-size: 12px;")
            val = self._book_meta.get(f, "")
            if isinstance(val, list):
                val_str = ", ".join(str(v) for v in val) if val else "(空)"
            else:
                val_str = str(val) if val else "(空)"
            val_lbl = QLabel(val_str)
            val_lbl.setWordWrap(True)
            val_lbl.setStyleSheet("color: #333; font-size: 12px;")
            self._current_fields[f] = val_lbl
            current_form.addRow(lbl, val_lbl)
        left_layout.addWidget(current_group)

        preview_group = QGroupBox("👁️ 合并后预览")
        preview_group.setStyleSheet("""
            QGroupBox {
                font-weight: bold;
                border: 2px solid #4a9eff;
                border-radius: 8px;
                margin-top: 8px;
                padding-top: 16px;
                background: #f5faff;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 6px;
                color: #1565c0;
            }
        """)
        preview_form = QFormLayout(preview_group)
        preview_form.setSpacing(8)
        self._preview_fields: dict = {}
        for f in META_FIELDS:
            lbl = QLabel(f"{FIELD_LABELS.get(f, f)}:")
            lbl.setStyleSheet("color: #666; font-size: 12px;")
            val_lbl = QLabel("(未勾选)")
            val_lbl.setWordWrap(True)
            val_lbl.setStyleSheet("color: #888; font-size: 12px;")
            self._preview_fields[f] = val_lbl
            preview_form.addRow(lbl, val_lbl)
        left_layout.addWidget(preview_group)

        splitter.addWidget(left_container)

        right_container = QWidget()
        right_layout = QVBoxLayout(right_container)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)

        results_header = QHBoxLayout()
        self.results_count_label = QLabel("🔍 搜索结果")
        self.results_count_label.setStyleSheet("font-weight: bold; font-size: 13px; color: #333;")
        results_header.addWidget(self.results_count_label)
        results_header.addStretch()
        right_layout.addLayout(results_header)

        self.results_scroll = QScrollArea()
        self.results_scroll.setWidgetResizable(True)
        self.results_scroll.setStyleSheet("""
            QScrollArea { border: none; background: transparent; }
            QScrollBar:vertical {
                background: #f0f0f0;
                width: 10px;
                border-radius: 5px;
            }
            QScrollBar::handle:vertical {
                background: #c0c0c0;
                border-radius: 5px;
                min-height: 30px;
            }
            QScrollBar::handle:vertical:hover { background: #a0a0a0; }
        """)
        self.results_container = QWidget()
        self.results_inner = QVBoxLayout(self.results_container)
        self.results_inner.setContentsMargins(0, 0, 0, 0)
        self.results_inner.setSpacing(10)
        self.results_inner.addStretch()
        self.results_scroll.setWidget(self.results_container)
        right_layout.addWidget(self.results_scroll, 1)

        splitter.addWidget(right_container)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 6)
        main_layout.addWidget(splitter, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.setStyleSheet("""
            QPushButton {
                background: white;
                border: 1px solid #ddd;
                border-radius: 6px;
                padding: 8px 24px;
                font-size: 13px;
            }
            QPushButton:hover { background: #f5f5f5; }
        """)
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)

        self.apply_btn = QPushButton("✅ 确认应用")
        self.apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_btn.setStyleSheet("""
            QPushButton {
                background: #43a047;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 8px 28px;
                font-weight: bold;
                font-size: 13px;
            }
            QPushButton:hover { background: #388e3c; }
            QPushButton:disabled { background: #a5d6a7; }
        """)
        self.apply_btn.clicked.connect(self._on_apply)
        btn_row.addWidget(self.apply_btn)

        main_layout.addLayout(btn_row)

        self._refresh_preview()

        if self.search_edit.text().strip():
            QTimer.singleShot(100, self._do_search)

    def _do_search(self):
        query = self.search_edit.text().strip()
        if not query:
            return
        self._start_search(query, is_isbn=False)

    def _do_isbn_search(self):
        query = self.search_edit.text().strip()
        if not query:
            return
        self._start_search(query, is_isbn=True)

    def _start_search(self, query: str, is_isbn: bool):
        self.progress.setVisible(True)
        self.search_btn.setEnabled(False)
        self.isbn_search_btn.setEnabled(False)
        self.status_label.setText("正在搜索...")
        self._clear_results()

        self._worker = _SearchWorker(self._source_manager, query, self._book_meta, is_isbn)
        self._worker.done.connect(self._on_search_done)
        self._worker.progress.connect(self._on_search_progress)
        self._worker.start()

    def _on_search_progress(self, msg: str):
        self.status_label.setText(msg)

    def _on_search_done(self, results: list):
        self.progress.setVisible(False)
        self.search_btn.setEnabled(True)
        self.isbn_search_btn.setEnabled(True)
        self._results = results
        self.results_count_label.setText(f"🔍 搜索结果 ({len(results)})")

        if not results:
            self.status_label.setText("未找到匹配结果，请尝试其他关键词")
        else:
            self.status_label.setText(f"找到 {len(results)} 个结果，按匹配度排序")

        for r in results:
            card = ResultCard(r, self._book_meta)
            card.field_toggled.connect(self._on_field_toggled)
            card.select_all_requested.connect(self._on_select_all)
            card.recommend_requested.connect(self._on_recommend)
            self._cards[id(r)] = card
            self.results_inner.insertWidget(self.results_inner.count() - 1, card)

        if results:
            best = results[0]
            recommended = self._source_manager.get_recommended_fields(best, self._book_meta)
            card = self._cards.get(id(best))
            if card:
                for f in recommended:
                    card.set_field_checked(f, True)
                    self._mark_field(best, f, True)
            self._refresh_preview()

    def _clear_results(self):
        self._selected_fields.clear()
        self._cards.clear()
        while self.results_inner.count() > 1:
            item = self.results_inner.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        self._refresh_preview()

    def _mark_field(self, result: SearchResult, field: str, checked: bool):
        rid = id(result)
        if rid not in self._selected_fields:
            self._selected_fields[rid] = set()
        if checked:
            self._selected_fields[rid].add(field)
        else:
            self._selected_fields[rid].discard(field)
            if not self._selected_fields[rid]:
                del self._selected_fields[rid]

    def _on_field_toggled(self, result: SearchResult, field: str, checked: bool):
        for r in self._results:
            if id(r) != id(result):
                card = self._cards.get(id(r))
                if card:
                    card.set_field_checked(field, False)
                rid = id(r)
                if rid in self._selected_fields:
                    self._selected_fields[rid].discard(field)
        self._mark_field(result, field, checked)
        self._refresh_preview()

    def _on_select_all(self, result: SearchResult, checked: bool):
        card = self._cards.get(id(result))
        if not card:
            return
        card.set_all_fields(checked)
        for f in result.non_empty_fields():
            if checked:
                for r in self._results:
                    if id(r) != id(result):
                        other_card = self._cards.get(id(r))
                        if other_card:
                            other_card.set_field_checked(f, False)
                        rid = id(r)
                        if rid in self._selected_fields:
                            self._selected_fields[rid].discard(f)
            self._mark_field(result, f, checked)
        self._refresh_preview()

    def _on_recommend(self, result: SearchResult):
        card = self._cards.get(id(result))
        if not card:
            return
        recommended = self._source_manager.get_recommended_fields(result, self._book_meta)
        card.set_all_fields(False)
        rid = id(result)
        if rid in self._selected_fields:
            self._selected_fields[rid].clear()
        for f in recommended:
            card.set_field_checked(f, True)
            for r in self._results:
                if id(r) != id(result):
                    other_card = self._cards.get(id(r))
                    if other_card:
                        other_card.set_field_checked(f, False)
                    other_rid = id(r)
                    if other_rid in self._selected_fields:
                        self._selected_fields[other_rid].discard(f)
            self._mark_field(result, f, True)
        self._refresh_preview()

    def _refresh_preview(self):
        merged = dict(self._book_meta)
        for result in self._results:
            rid = id(result)
            fields = self._selected_fields.get(rid, set())
            for f in fields:
                val = result.get_field(f)
                if isinstance(val, list):
                    if val:
                        merged[f] = val
                elif val:
                    merged[f] = val

        for f in META_FIELDS:
            val = merged.get(f, "")
            if isinstance(val, list):
                val_str = ", ".join(str(v) for v in val) if val else "(空)"
            else:
                val_str = str(val) if val else "(空)"
            old_val = self._book_meta.get(f, "")
            if isinstance(old_val, list):
                old_val = ", ".join(str(v) for v in old_val)

            lbl = self._preview_fields[f]
            changed = str(val) != str(self._book_meta.get(f, "")) and (
                bool(val) or bool(self._book_meta.get(f, ""))
            )
            if changed:
                if not old_val and val:
                    lbl.setStyleSheet("color: #2e7d32; font-weight: bold; font-size: 12px;")
                else:
                    lbl.setStyleSheet("color: #1565c0; font-weight: bold; font-size: 12px;")
            else:
                lbl.setStyleSheet("color: #555; font-size: 12px;")
            lbl.setText(val_str)

        total_selected = sum(len(s) for s in self._selected_fields.values())
        if total_selected > 0:
            self.apply_btn.setText(f"✅ 确认应用 ({total_selected} 个字段)")
            self.apply_btn.setEnabled(True)
        else:
            self.apply_btn.setText("✅ 确认应用")
            self.apply_btn.setEnabled(False)

    def _collect_changes(self) -> dict:
        changes = {}
        for result in self._results:
            rid = id(result)
            fields = self._selected_fields.get(rid, set())
            for f in fields:
                val = result.get_field(f)
                if isinstance(val, list):
                    if val:
                        changes[f] = val
                elif val:
                    changes[f] = val
        return changes

    def _on_apply(self):
        changes = self._collect_changes()
        if not changes:
            QMessageBox.information(self, "提示", "请先勾选要更新的字段")
            return
        self.accept()

    def get_selected_data(self) -> dict:
        return self._collect_changes()
