from PyQt6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox,
    QToolButton, QPushButton, QWidget, QGraphicsDropShadowEffect
)
from PyQt6.QtCore import Qt, pyqtSignal, QTimer
from PyQt6.QtGui import QPixmap, QFont, QColor

from ..network.manager import SearchResult, META_FIELDS, FIELD_LABELS
from .search_workers import CoverLoader


SOURCE_ICONS = {
    "douban": "🟢",
    "openlibrary": "📚",
}

SOURCE_NAMES = {
    "douban": "豆瓣读书",
    "openlibrary": "OpenLibrary",
}

LIST_FIELDS = {"tags"}


def _get_diff_style(old_val, new_val):
    if isinstance(old_val, list):
        old_val = ", ".join(str(v) for v in old_val) if old_val else ""
    if isinstance(new_val, list):
        new_val = ", ".join(str(v) for v in new_val) if new_val else ""
    if not old_val and new_val:
        return "color: #2e7d32; font-weight: bold;"
    if old_val and new_val and str(old_val) != str(new_val):
        return "color: #1565c0; font-weight: bold;"
    return "color: #555;"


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
        self._field_labels: dict = {}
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
        key = self._result.source_url or self._result.title or str(id(self._result))
        self._cover_loader = CoverLoader(self._result.cover_url, key)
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
            cb.stateChanged.connect(
                lambda state, field=f: self.field_toggled.emit(
                    self._result, field, state == Qt.CheckState.Checked.value
                )
            )
            self._field_checkboxes[f] = cb
            row.addWidget(cb)

            label_layout = QVBoxLayout()
            label_layout.setSpacing(2)

            name_lbl = QLabel(FIELD_LABELS.get(f, f))
            if f in LIST_FIELDS:
                name_lbl.setText(f"{FIELD_LABELS.get(f, f)} (可多选合并)")
            name_lbl.setStyleSheet("color: #888; font-size: 11px;")
            label_layout.addWidget(name_lbl)

            display = val_str[:120] + ("..." if len(val_str) > 120 else "")
            old_val = self._book_meta.get(f, "")
            style = _get_diff_style(old_val, val_str)
            val_lbl = QLabel(display)
            val_lbl.setStyleSheet(style)
            val_lbl.setWordWrap(True)
            label_layout.addWidget(val_lbl)
            self._field_labels[f] = val_lbl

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

    def get_checkable_fields(self) -> list:
        return list(self._field_checkboxes.keys())

    def is_field_checked(self, field: str) -> bool:
        cb = self._field_checkboxes.get(field)
        return cb.isChecked() if cb else False

    def update_book_meta(self, book_meta: dict):
        self._book_meta = book_meta
        self.refresh_styles()

    def refresh_styles(self):
        for f, lbl in self._field_labels.items():
            val = self._result.get_field(f)
            if isinstance(val, list):
                val_str = ", ".join(str(v) for v in val) if val else ""
            else:
                val_str = str(val) if val else ""
            old_val = self._book_meta.get(f, "")
            style = _get_diff_style(old_val, val_str)
            lbl.setStyleSheet(style)

    def cleanup(self):
        if self._cover_loader and self._cover_loader.isRunning():
            self._cover_loader.terminate()
            self._cover_loader.wait()
