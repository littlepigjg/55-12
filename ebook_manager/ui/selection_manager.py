import threading
from typing import Dict, Set, List, Optional, Any
from dataclasses import dataclass, field

from ..network.manager import SearchResult


LIST_FIELDS = {"tags"}


@dataclass
class FieldSelection:
    result_id: int
    field: str
    result: SearchResult


class SelectionManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._scalar_selections: Dict[str, FieldSelection] = {}
        self._list_selections: Dict[str, Set[int]] = {}
        self._result_fields: Dict[int, Set[str]] = {}
        self._results: Dict[int, SearchResult] = {}

    def reset(self):
        with self._lock:
            self._scalar_selections.clear()
            self._list_selections.clear()
            self._result_fields.clear()
            self._results.clear()

    def register_result(self, result: SearchResult):
        with self._lock:
            rid = id(result)
            self._results[rid] = result

    def unregister_result(self, result: SearchResult):
        with self._lock:
            rid = id(result)
            fields = self._result_fields.pop(rid, set())
            for f in fields:
                if f in LIST_FIELDS:
                    if f in self._list_selections:
                        self._list_selections[f].discard(rid)
                        if not self._list_selections[f]:
                            del self._list_selections[f]
                else:
                    if self._scalar_selections.get(f) and self._scalar_selections[f].result_id == rid:
                        del self._scalar_selections[f]
            self._results.pop(rid, None)

    def set_field(
        self,
        result: SearchResult,
        field: str,
        selected: bool,
        exclusive: bool = True,
    ) -> List[FieldSelection]:
        changed = []
        with self._lock:
            rid = id(result)
            self._results[rid] = result

            if rid not in self._result_fields:
                self._result_fields[rid] = set()

            if field in LIST_FIELDS:
                if field not in self._list_selections:
                    self._list_selections[field] = set()
                if selected:
                    self._list_selections[field].add(rid)
                    self._result_fields[rid].add(field)
                    changed.append(FieldSelection(rid, field, result))
                else:
                    self._list_selections[field].discard(rid)
                    self._result_fields[rid].discard(field)
                    if not self._list_selections[field]:
                        del self._list_selections[field]
            else:
                if selected:
                    if exclusive and field in self._scalar_selections:
                        old = self._scalar_selections[field]
                        old_rid = old.result_id
                        if old_rid in self._result_fields:
                            self._result_fields[old_rid].discard(field)
                        changed.append(FieldSelection(old_rid, field, old.result))
                    self._scalar_selections[field] = FieldSelection(rid, field, result)
                    self._result_fields[rid].add(field)
                    changed.append(FieldSelection(rid, field, result))
                else:
                    if field in self._scalar_selections and self._scalar_selections[field].result_id == rid:
                        del self._scalar_selections[field]
                        self._result_fields[rid].discard(field)
                        changed.append(FieldSelection(rid, field, result))

            if rid in self._result_fields and not self._result_fields[rid]:
                del self._result_fields[rid]

        return changed

    def clear_result(self, result: SearchResult) -> List[FieldSelection]:
        changed = []
        with self._lock:
            rid = id(result)
            fields = self._result_fields.pop(rid, set())
            for f in fields:
                if f in LIST_FIELDS:
                    if f in self._list_selections:
                        self._list_selections[f].discard(rid)
                        if not self._list_selections[f]:
                            del self._list_selections[f]
                else:
                    if f in self._scalar_selections and self._scalar_selections[f].result_id == rid:
                        del self._scalar_selections[f]
                changed.append(FieldSelection(rid, f, result))
        return changed

    def set_all_fields(
        self,
        result: SearchResult,
        selected: bool,
        exclusive: bool = True,
    ) -> List[FieldSelection]:
        all_changed = []
        fields = result.non_empty_fields()
        for f in fields:
            changed = self.set_field(result, f, selected, exclusive=exclusive)
            all_changed.extend(changed)
        return all_changed

    def is_selected(self, result: SearchResult, field: str) -> bool:
        with self._lock:
            rid = id(result)
            if field in LIST_FIELDS:
                return rid in self._list_selections.get(field, set())
            else:
                sel = self._scalar_selections.get(field)
                return sel is not None and sel.result_id == rid

    def get_selected_fields(self, result: SearchResult) -> Set[str]:
        with self._lock:
            rid = id(result)
            return set(self._result_fields.get(rid, set()))

    def get_result_for_field(self, field: str) -> Optional[SearchResult]:
        with self._lock:
            if field in LIST_FIELDS:
                return None
            sel = self._scalar_selections.get(field)
            return sel.result if sel else None

    def get_results_for_field(self, field: str) -> List[SearchResult]:
        with self._lock:
            if field in LIST_FIELDS:
                rids = self._list_selections.get(field, set())
                return [self._results[rid] for rid in rids if rid in self._results]
            else:
                sel = self._scalar_selections.get(field)
                return [sel.result] if sel else []

    def get_all_selected_fields(self) -> Set[str]:
        with self._lock:
            fields = set(self._scalar_selections.keys())
            fields.update(self._list_selections.keys())
            return fields

    def get_scalar_selections(self) -> Dict[str, FieldSelection]:
        with self._lock:
            return dict(self._scalar_selections)

    def get_list_selections(self) -> Dict[str, List[SearchResult]]:
        with self._lock:
            result = {}
            for f, rids in self._list_selections.items():
                result[f] = [self._results[rid] for rid in rids if rid in self._results]
            return result

    def total_selected_count(self) -> int:
        with self._lock:
            count = len(self._scalar_selections)
            for rids in self._list_selections.values():
                count += len(rids)
            return count

    def has_any_selection(self) -> bool:
        with self._lock:
            return bool(self._scalar_selections or self._list_selections)

    def merge_changes(self, base_meta: Dict[str, Any]) -> Dict[str, Any]:
        merged = dict(base_meta)
        with self._lock:
            for f, sel in self._scalar_selections.items():
                val = sel.result.get_field(f)
                if isinstance(val, list):
                    if val:
                        merged[f] = val
                elif val:
                    merged[f] = val

            for f, results in self._list_selections.items():
                merged_vals = []
                seen = set()
                base_val = base_meta.get(f, [])
                if isinstance(base_val, list):
                    for v in base_val:
                        vs = str(v).strip()
                        if vs and vs not in seen:
                            seen.add(vs)
                            merged_vals.append(v)
                for rid in results:
                    result = self._results.get(rid)
                    if not result:
                        continue
                    vals = result.get_field(f)
                    if not isinstance(vals, list):
                        vals = [vals]
                    for v in vals:
                        vs = str(v).strip()
                        if vs and vs not in seen:
                            seen.add(vs)
                            merged_vals.append(v)
                if merged_vals:
                    merged[f] = merged_vals

        return merged

    def collect_changes(self) -> Dict[str, Any]:
        changes: Dict[str, Any] = {}
        with self._lock:
            for f, sel in self._scalar_selections.items():
                val = sel.result.get_field(f)
                if isinstance(val, list):
                    if val:
                        changes[f] = val
                elif val:
                    changes[f] = val

            for f, results in self._list_selections.items():
                merged_vals = []
                seen = set()
                for rid in results:
                    result = self._results.get(rid)
                    if not result:
                        continue
                    vals = result.get_field(f)
                    if not isinstance(vals, list):
                        vals = [vals]
                    for v in vals:
                        vs = str(v).strip()
                        if vs and vs not in seen:
                            seen.add(vs)
                            merged_vals.append(v)
                if merged_vals:
                    changes[f] = merged_vals

        return changes
