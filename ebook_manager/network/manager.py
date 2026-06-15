import threading
import time
import hashlib
import re
from typing import List, Optional, Dict, Any, Tuple
from dataclasses import dataclass, field

from .douban import DoubanSource
from .openlibrary import OpenLibrarySource


META_FIELDS = [
    "title", "author", "publisher", "publish_date", "isbn",
    "language", "description", "tags", "cover_url"
]

FIELD_LABELS = {
    "title": "书名",
    "author": "作者",
    "publisher": "出版社",
    "publish_date": "出版日期",
    "isbn": "ISBN",
    "language": "语言",
    "description": "简介",
    "tags": "标签",
    "cover_url": "封面",
}


@dataclass
class SearchResult:
    source: str = ""
    title: str = ""
    author: str = ""
    publisher: str = ""
    publish_date: str = ""
    isbn: str = ""
    language: str = ""
    description: str = ""
    tags: list = field(default_factory=list)
    cover_url: str = ""
    source_url: str = ""
    rating: str = ""
    subject_id: str = ""
    confidence: float = 0.0
    field_confidence: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "title": self.title,
            "author": self.author,
            "publisher": self.publisher,
            "publish_date": self.publish_date,
            "isbn": self.isbn,
            "language": self.language,
            "description": self.description,
            "tags": self.tags,
            "cover_url": self.cover_url,
            "source_url": self.source_url,
            "rating": self.rating,
            "subject_id": self.subject_id,
            "confidence": self.confidence,
            "field_confidence": self.field_confidence,
        }

    def get_field(self, name: str) -> Any:
        return getattr(self, name, "")

    def non_empty_fields(self) -> List[str]:
        result = []
        for f in META_FIELDS:
            val = self.get_field(f)
            if val and (not isinstance(val, list) or len(val) > 0):
                result.append(f)
        return result


class SearchCache:
    def __init__(self, ttl_seconds: int = 300):
        self._ttl = ttl_seconds
        self._cache: Dict[str, Tuple[float, List[SearchResult]]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _make_key(query: str, sources: List[str]) -> str:
        key_str = f"{query.lower().strip()}|{'|'.join(sorted(sources))}"
        return hashlib.md5(key_str.encode("utf-8")).hexdigest()

    def get(self, query: str, sources: List[str]) -> Optional[List[SearchResult]]:
        key = self._make_key(query, sources)
        with self._lock:
            entry = self._cache.get(key)
            if entry and (time.time() - entry[0]) < self._ttl:
                return [SearchResult(**r.to_dict()) for r in entry[1]]
            if entry:
                del self._cache[key]
            return None

    def put(self, query: str, sources: List[str], results: List[SearchResult]):
        key = self._make_key(query, sources)
        with self._lock:
            self._cache[key] = (time.time(), [SearchResult(**r.to_dict()) for r in results])

    def clear(self):
        with self._lock:
            self._cache.clear()


class MatchScorer:
    @staticmethod
    def _normalize(s: str) -> str:
        if not s:
            return ""
        s = s.lower().strip()
        s = re.sub(r"[\s\-_:：,，.。/\\()（）\[\]【】]+", "", s)
        return s

    @staticmethod
    def _str_similarity(a: str, b: str) -> float:
        na, nb = MatchScorer._normalize(a), MatchScorer._normalize(b)
        if not na or not nb:
            return 0.0
        if na == nb:
            return 1.0
        if na in nb or nb in na:
            overlap = min(len(na), len(nb)) / max(len(na), len(nb))
            return 0.7 + 0.3 * overlap
        matches = 0
        for c in set(na):
            if c in nb:
                matches += 1
        return matches / max(len(set(na)), 1) * 0.5

    @staticmethod
    def compute_overall_confidence(result: SearchResult, book_meta: Dict[str, Any]) -> float:
        scores = []
        weights = {
            "title": 0.4,
            "author": 0.3,
            "isbn": 0.2,
            "publisher": 0.1,
        }
        for field, weight in weights.items():
            bv = book_meta.get(field, "") or ""
            rv = result.get_field(field) or ""
            if bv and rv:
                sim = MatchScorer._str_similarity(str(bv), str(rv))
                scores.append(sim * weight)
        if not scores:
            return 0.3
        total_weight = sum(w for f, w in weights.items() if book_meta.get(f) and result.get_field(f))
        return sum(scores) / max(total_weight, 0.01) if total_weight > 0 else 0.3

    @staticmethod
    def compute_field_confidence(result: SearchResult, book_meta: Dict[str, Any]) -> Dict[str, float]:
        field_conf = {}
        for f in META_FIELDS:
            rv = result.get_field(f)
            if not rv and (not isinstance(rv, list) or len(rv) == 0):
                field_conf[f] = 0.0
                continue
            bv = book_meta.get(f, "") or ""
            if not bv:
                field_conf[f] = 0.6
            else:
                sim = MatchScorer._str_similarity(str(bv), str(rv))
                if sim > 0.8:
                    field_conf[f] = 0.95
                elif sim > 0.5:
                    field_conf[f] = 0.7 + sim * 0.2
                else:
                    field_conf[f] = 0.3 + sim * 0.3
        return field_conf


def _dict_to_result(d: Dict[str, Any]) -> SearchResult:
    return SearchResult(
        source=d.get("source", ""),
        title=d.get("title", ""),
        author=d.get("author", ""),
        publisher=d.get("publisher", ""),
        publish_date=d.get("publish_date", ""),
        isbn=d.get("isbn", ""),
        language=d.get("language", ""),
        description=d.get("description", ""),
        tags=d.get("tags", []) or [],
        cover_url=d.get("cover_url", ""),
        source_url=d.get("source_url", ""),
        rating=d.get("rating", ""),
        subject_id=d.get("subject_id", ""),
    )


class NetworkSourceManager:
    def __init__(self):
        self.douban = DoubanSource()
        self.openlibrary = OpenLibrarySource()
        self.cache = SearchCache(ttl_seconds=600)
        self._default_timeout = 15

    def search(
        self,
        query: str,
        sources: Optional[List[str]] = None,
        max_results: int = 5,
        book_meta: Optional[Dict[str, Any]] = None,
        use_cache: bool = True,
        timeout: Optional[int] = None,
    ) -> List[SearchResult]:
        if sources is None:
            sources = ["douban", "openlibrary"]
        if not query.strip():
            return []

        if use_cache:
            cached = self.cache.get(query, sources)
            if cached is not None:
                if book_meta:
                    for r in cached:
                        r.confidence = MatchScorer.compute_overall_confidence(r, book_meta)
                        r.field_confidence = MatchScorer.compute_field_confidence(r, book_meta)
                    cached.sort(key=lambda x: x.confidence, reverse=True)
                return cached

        timeout = timeout or self._default_timeout
        raw_results = self._concurrent_search(query, sources, max_results, timeout)

        results = [_dict_to_result(d) for d in raw_results]
        results = self._deduplicate(results)

        if book_meta:
            for r in results:
                r.confidence = MatchScorer.compute_overall_confidence(r, book_meta)
                r.field_confidence = MatchScorer.compute_field_confidence(r, book_meta)
            results.sort(key=lambda x: x.confidence, reverse=True)
        else:
            results.sort(key=lambda x: (0 if x.rating else 1, -len(x.non_empty_fields())))

        if use_cache:
            self.cache.put(query, sources, results)

        return results

    def _concurrent_search(
        self, query: str, sources: List[str], max_results: int, timeout: int
    ) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        errors: Dict[str, str] = {}
        lock = threading.Lock()

        def _search_source(source_name: str, source_obj):
            try:
                src_results = source_obj.search_by_title(query, max_results)
                with lock:
                    results.extend(src_results)
            except Exception as e:
                with lock:
                    errors[source_name] = str(e)

        threads = []
        if "douban" in sources:
            t = threading.Thread(target=_search_source, args=("douban", self.douban))
            t.daemon = True
            threads.append(t)
        if "openlibrary" in sources:
            t = threading.Thread(target=_search_source, args=("openlibrary", self.openlibrary))
            t.daemon = True
            threads.append(t)

        for t in threads:
            t.start()

        deadline = time.time() + timeout
        for t in threads:
            remaining = max(0.1, deadline - time.time())
            t.join(timeout=remaining)

        return results

    def search_by_isbn(
        self,
        isbn: str,
        sources: Optional[List[str]] = None,
        book_meta: Optional[Dict[str, Any]] = None,
        timeout: Optional[int] = None,
    ) -> Optional[SearchResult]:
        if sources is None:
            sources = ["douban", "openlibrary"]
        clean_isbn = re.sub(r"[-\s]", "", isbn)
        if not clean_isbn:
            return None

        timeout = timeout or self._default_timeout
        result_holder: Dict[str, Any] = {"result": None}
        lock = threading.Lock()

        def _try_source(source_name: str, source_obj):
            try:
                r = source_obj.search_by_isbn(clean_isbn)
                if r:
                    with lock:
                        if result_holder["result"] is None:
                            result_holder["result"] = r
            except Exception:
                pass

        threads = []
        for name in sources:
            src = self.douban if name == "douban" else (self.openlibrary if name == "openlibrary" else None)
            if src:
                t = threading.Thread(target=_try_source, args=(name, src))
                t.daemon = True
                threads.append(t)

        for t in threads:
            t.start()
        deadline = time.time() + timeout
        for t in threads:
            remaining = max(0.1, deadline - time.time())
            t.join(timeout=remaining)

        if result_holder["result"]:
            sr = _dict_to_result(result_holder["result"])
            if book_meta:
                sr.confidence = MatchScorer.compute_overall_confidence(sr, book_meta)
                sr.field_confidence = MatchScorer.compute_field_confidence(sr, book_meta)
            return sr
        return None

    def fetch_detail(self, result: SearchResult) -> SearchResult:
        if result.source == "douban" and result.subject_id:
            try:
                detail = self.douban.get_book_detail(result.subject_id)
                if detail:
                    for k, v in detail.items():
                        if v and hasattr(result, k) and not getattr(result, k):
                            setattr(result, k, v)
            except Exception:
                pass
        return result

    @staticmethod
    def _deduplicate(results: List[SearchResult]) -> List[SearchResult]:
        seen = set()
        unique = []
        for r in results:
            key_parts = []
            if r.isbn:
                key_parts.append(("isbn", MatchScorer._normalize(r.isbn)))
            title_norm = MatchScorer._normalize(r.title)
            author_norm = MatchScorer._normalize(r.author)
            if title_norm and author_norm:
                key_parts.append(("ta", f"{title_norm}|{author_norm}"))
            if title_norm and r.publisher:
                key_parts.append(("tp", f"{title_norm}|{MatchScorer._normalize(r.publisher)}"))

            is_dup = False
            for k in key_parts:
                if k in seen:
                    is_dup = True
                    break
            if is_dup:
                continue
            for k in key_parts:
                seen.add(k)
            unique.append(r)
        return unique

    def get_recommended_fields(self, result: SearchResult, book_meta: Dict[str, Any]) -> List[str]:
        recommended = []
        if not result.field_confidence:
            result.field_confidence = MatchScorer.compute_field_confidence(result, book_meta)
        for f in result.non_empty_fields():
            bv = book_meta.get(f, "")
            conf = result.field_confidence.get(f, 0.0)
            if not bv and conf >= 0.5:
                recommended.append(f)
            elif bv and conf >= 0.85:
                recommended.append(f)
        return recommended
