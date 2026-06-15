from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton,
    QLabel, QProgressBar, QScrollArea, QWidget, QGroupBox,
    QFormLayout, QSplitter, QToolButton, QMessageBox
)
from PyQt6.QtCore import Qt, pyqtSignal, QTimer
from PyQt6.QtGui import QFont

from ..network.manager import (
    NetworkSourceManager, SearchResult, META_FIELDS, FIELD_LABELS
)
from ..models import BookMeta
from .search_workers import SearchWorker
from .search_result_card import ResultCard, LIST_FIELDS
from .selection_manager import SelectionManager, FieldSelection


class OnlineSearchDialog(QDialog):
    applied = pyqtSignal(dict)

    def __init__(self, books: list, source_manager: NetworkSourceManager, parent=None):
        super().__init__(parent)
        self._books = books
        self._source_manager = source_manager
        self._results: list = []
        self._cards: dict = {}
        self._worker = None
        self._selection_mgr = SelectionManager()
        self._applied_count = 0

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

        self.clear_all_btn = QToolButton()
        self.clear_all_btn.setText("清除所有勾选")
        self.clear_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_all_btn.setStyleSheet("""
            QToolButton {
                border: 1px solid #e53935;
                border-radius: 4px;
                padding: 4px 10px;
                background: white;
                font-size: 12px;
                color: #e53935;
            }
            QToolButton:hover { background: #fff0f0; }
        """)
        self.clear_all_btn.clicked.connect(self._clear_all_selections)
        results_header.addWidget(self.clear_all_btn)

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

        self.close_btn = QPushButton("关闭")
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setStyleSheet("""
            QPushButton {
                background: white;
                border: 1px solid #ddd;
                border-radius: 6px;
                padding: 8px 24px;
                font-size: 13px;
            }
            QPushButton:hover { background: #f5f5f5; }
        """)
        self.close_btn.clicked.connect(self.close)
        btn_row.addWidget(self.close_btn)

        self.apply_btn = QPushButton("✅ 应用")
        self.apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_btn.setEnabled(False)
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
        if self._worker and self._worker.isRunning():
            self._worker.terminate()
            self._worker.wait()

        self.progress.setVisible(True)
        self.search_btn.setEnabled(False)
        self.isbn_search_btn.setEnabled(False)
        self.status_label.setText("正在搜索...")
        self._clear_results()

        self._worker = SearchWorker(
            self._source_manager, query, self._book_meta,
            is_isbn=is_isbn, max_results=5, use_cache=True
        )
        self._worker.done.connect(self._on_search_done)
        self._worker.progress.connect(self._on_search_progress)
        self._worker.error.connect(self._on_search_error)
        self._worker.start()

    def _on_search_progress(self, msg: str):
        self.status_label.setText(msg)

    def _on_search_error(self, err: str):
        self.status_label.setText(f"搜索出错: {err}")

    def _on_search_done(self, results: list):
        self.progress.setVisible(False)
        self.search_btn.setEnabled(True)
        self.isbn_search_btn.setEnabled(True)

        self._results = results
        self.results_count_label.setText(f"🔍 搜索结果 ({len(results)})")

        for r in results:
            self._selection_mgr.register_result(r)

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
            if card and recommended:
                for f in recommended:
                    self._selection_mgr.set_field(best, f, True, exclusive=True)
                self._sync_card_ui()
            self._refresh_preview()

    def _clear_results(self):
        if self._worker and self._worker.isRunning():
            self._worker.terminate()
            self._worker.wait()

        self._results = []

        for card in self._cards.values():
            card.cleanup()

        self._cards.clear()

        self._selection_mgr.reset()

        while self.results_inner.count() > 1:
            item = self.results_inner.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        self._refresh_preview()

    def _sync_card_ui(self):
        for result in self._results:
            card = self._cards.get(id(result))
            if not card:
                continue
            fields = card.get_checkable_fields()
            for f in fields:
                selected = self._selection_mgr.is_selected(result, f)
                card.set_field_checked(f, selected)

    def _on_field_toggled(self, result: SearchResult, field: str, checked: bool):
        self._selection_mgr.set_field(result, field, checked, exclusive=True)
        self._sync_card_ui()
        self._refresh_preview()

    def _on_select_all(self, result: SearchResult, checked: bool):
        self._selection_mgr.set_all_fields(result, checked, exclusive=True)
        self._sync_card_ui()
        self._refresh_preview()

    def _on_recommend(self, result: SearchResult):
        self._selection_mgr.clear_result(result)
        recommended = self._source_manager.get_recommended_fields(result, self._book_meta)
        for f in recommended:
            self._selection_mgr.set_field(result, f, True, exclusive=True)
        self._sync_card_ui()
        self._refresh_preview()

    def _clear_all_selections(self):
        self._selection_mgr.reset()
        for r in self._results:
            self._selection_mgr.register_result(r)
        self._sync_card_ui()
        self._refresh_preview()

    def _refresh_preview(self):
        merged = self._selection_mgr.merge_changes(self._book_meta)

        for f in META_FIELDS:
            val = merged.get(f, "")
            if isinstance(val, list):
                val_str = ", ".join(str(v) for v in val) if val else "(空)"
            else:
                val_str = str(val) if val else "(空)"
            old_val = self._book_meta.get(f, "")
            if isinstance(old_val, list):
                old_val_str = ", ".join(str(v) for v in old_val) if old_val else ""
            else:
                old_val_str = str(old_val) if old_val else ""

            lbl = self._preview_fields[f]

            def vals_equal(a, b):
                if isinstance(a, list) and isinstance(b, list):
                    return sorted(str(x) for x in a) == sorted(str(x) for x in b)
                return str(a) == str(b)

            changed = not vals_equal(val, self._book_meta.get(f, "")) and (
                bool(val) or bool(self._book_meta.get(f, ""))
            )

            if changed:
                if not old_val_str and val_str and val_str != "(空)":
                    lbl.setStyleSheet("color: #2e7d32; font-weight: bold; font-size: 12px;")
                else:
                    lbl.setStyleSheet("color: #1565c0; font-weight: bold; font-size: 12px;")
            else:
                lbl.setStyleSheet("color: #555; font-size: 12px;")
            lbl.setText(val_str)

        total_selected = self._selection_mgr.total_selected_count()
        if total_selected > 0:
            self.apply_btn.setText(f"✅ 确认应用 ({total_selected} 个字段)")
            self.apply_btn.setEnabled(True)
        else:
            self.apply_btn.setText("✅ 确认应用")
            self.apply_btn.setEnabled(False)

    def _collect_changes(self) -> dict:
        return self._selection_mgr.collect_changes()

    def _on_apply(self):
        changes = self._collect_changes()
        if not changes:
            QMessageBox.information(self, "提示", "请先勾选要更新的字段")
            return

        self.applied.emit(changes)
        self._update_base_meta(changes)
        self._applied_count += 1

        field_names = ", ".join(FIELD_LABELS.get(f, f) for f in changes.keys())
        self.status_label.setText(f"✅ 已应用 {len(changes)} 个字段: {field_names}（累计 {self._applied_count} 次）")

        self._selection_mgr.reset()
        for r in self._results:
            self._selection_mgr.register_result(r)
        self._sync_card_ui()
        self._refresh_preview()

    def get_selected_data(self) -> dict:
        return self._collect_changes()

    def _update_base_meta(self, changes: dict):
        merged = self._selection_mgr.merge_changes(self._book_meta)
        self._book_meta = merged

        for f in META_FIELDS:
            val = merged.get(f, "")
            if isinstance(val, list):
                val_str = ", ".join(str(v) for v in val) if val else "(空)"
            else:
                val_str = str(val) if val else "(空)"
            lbl = self._current_fields.get(f)
            if lbl:
                lbl.setText(val_str)

        for result in self._results:
            card = self._cards.get(id(result))
            if card:
                card.update_book_meta(self._book_meta)

    def closeEvent(self, event):
        if self._worker and self._worker.isRunning():
            self._worker.terminate()
            self._worker.wait()
        for card in self._cards.values():
            card.cleanup()
        super().closeEvent(event)

    def done(self, r):
        if self._worker and self._worker.isRunning():
            self._worker.terminate()
            self._worker.wait()
        for card in self._cards.values():
            card.cleanup()
        super().done(r)
