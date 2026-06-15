from PyQt6.QtCore import QThread, pyqtSignal, QByteArray
from PyQt6.QtGui import QPixmap

from ..network.manager import NetworkSourceManager


class CoverLoader(QThread):
    loaded = pyqtSignal(str, QPixmap)
    failed = pyqtSignal(str)

    def __init__(self, url: str, key: str, timeout: int = 8):
        super().__init__()
        self._url = url
        self._key = key
        self._timeout = timeout

    def run(self):
        if not self._url:
            self.failed.emit(self._key)
            return
        try:
            import requests
            resp = requests.get(
                self._url,
                timeout=self._timeout,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            )
            if resp.status_code == 200:
                pix = QPixmap()
                pix.loadFromData(QByteArray(resp.content))
                if not pix.isNull():
                    self.loaded.emit(self._key, pix)
                    return
        except Exception:
            pass
        self.failed.emit(self._key)


class SearchWorker(QThread):
    done = pyqtSignal(list)
    progress = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(
        self,
        mgr: NetworkSourceManager,
        query: str,
        book_meta: dict,
        is_isbn: bool = False,
        max_results: int = 5,
        use_cache: bool = True,
    ):
        super().__init__()
        self._mgr = mgr
        self._query = query
        self._book_meta = book_meta
        self._is_isbn = is_isbn
        self._max_results = max_results
        self._use_cache = use_cache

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
                self.progress.emit("正在搜索多个数据源...")
                results = self._mgr.search(
                    self._query,
                    book_meta=self._book_meta,
                    max_results=self._max_results,
                    use_cache=self._use_cache,
                )
                self.done.emit(results)
        except Exception as e:
            self.error.emit(str(e))
            self.done.emit([])
