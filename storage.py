"""Atomic local storage for preferences, session state, cached drafts, and copy history."""

from __future__ import annotations

import csv
import datetime
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
import uuid

from core import total_miles
from load_parser import parse_dat_text

MAX_JSON_BYTES = 5_000_000
DEFAULT_QUICK_COMMODITIES = ["FAK", "Freight of All Kinds", "General Freight", "Unknown"]


def _package_local_folder() -> Path | None:
    if os.name != "nt":
        return None
    import ctypes

    # Probe package identity before importing WinRT on the portable startup path.
    length = ctypes.c_uint32()
    status = ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(length), None)
    if status == 15700:  # APPMODEL_ERROR_NO_PACKAGE
        return None
    if status != 122:  # ERROR_INSUFFICIENT_BUFFER means the package name exists.
        raise ctypes.WinError(status)
    from winsdk.windows.storage import ApplicationData

    return Path(ApplicationData.current.local_folder.path)


def default_data_dir(app_root: Path) -> Path:
    """MSIX installations are read-only. Portable copies keep data beside the EXE."""
    return (_package_local_folder() or app_root) / "data"


def is_valid_draft_id(value: object) -> bool:
    """Allow only internally generated 32-char lowercase hex identifiers."""
    text = str(value or "")
    return len(text) == 32 and all(ch in "0123456789abcdef" for ch in text)


def read_json_safe(path: Path, max_bytes: int = MAX_JSON_BYTES):
    """Read and parse JSON with a file-size cap; return None on any error."""
    try:
        stat = path.stat()
        if not path.is_file() or stat.st_size > max_bytes:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, RecursionError):
        return None


def write_json_atomic(path: Path, payload: object, *, indent: int | None = None) -> None:
    """Write JSON to a unique temp file in the target directory and atomically replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=indent)
            handle.flush()
            if os.fstat(handle.fileno()).st_size > MAX_JSON_BYTES:
                raise OSError("Record exceeds the local storage limit")
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def sanitize_insights(value: object) -> dict:
    """Clamp restored DAT insights to safe, bounded types."""
    if not isinstance(value, dict):
        return {}

    def _clean_list(key: str, max_items: int, max_len: int) -> list[str]:
        items = value.get(key)
        if not isinstance(items, list):
            return []
        cleaned = []
        for item in items:
            if isinstance(item, str):
                text = " ".join(item.split()).strip()
                if text:
                    cleaned.append(text[:max_len])
            if len(cleaned) >= max_items:
                break
        return cleaned

    equipment = value.get("equipment")
    comments = value.get("comments")
    return {
        "equipment": " ".join(equipment.split()).strip()[:120] if isinstance(equipment, str) else "",
        "comments": str(comments).strip()[:2000] if isinstance(comments, str) else "",
        "alerts": _clean_list("alerts", 16, 60),
        "phones": _clean_list("phones", 6, 40),
        "emails": _clean_list("emails", 6, 120),
    }


def sweep_orphaned_temp_dirs(base_dir: Path, prefix: str = "dat-offer-", min_age_seconds: float = 300.0) -> int:
    """Remove stale OCR temp directories left behind by prior crashes or kills."""
    removed = 0
    now = time.time()
    try:
        if not base_dir.is_dir():
            return 0
        for entry in base_dir.iterdir():
            if not entry.is_dir() or not entry.name.startswith(prefix):
                continue
            try:
                age = now - entry.stat().st_mtime
                if age >= min_age_seconds:
                    shutil.rmtree(entry, ignore_errors=False)
                    removed += 1
            except OSError:
                continue
    except OSError:
        return removed
    return removed


def load_preferences(data_dir: Path) -> dict:
    data = read_json_safe(data_dir / "preferences.json")
    return data if isinstance(data, dict) else {}


def save_preferences(data_dir: Path, prefs: dict) -> bool:
    try:
        write_json_atomic(data_dir / "preferences.json", prefs)
        return True
    except OSError:
        return False


def load_session_state(data_dir: Path) -> dict | None:
    data = read_json_safe(data_dir / "session_state.json")
    return data if isinstance(data, dict) else None


def save_session_state(data_dir: Path, payload: dict) -> bool:
    try:
        write_json_atomic(data_dir / "session_state.json", payload)
        return True
    except OSError:
        return False


def clear_session_state(data_dir: Path) -> bool:
    try:
        (data_dir / "session_state.json").unlink(missing_ok=True)
        return True
    except OSError:
        return False


class DraftStore:
    """Mtime-cached local draft repository under ``data_dir/drafts``."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self._cache: dict[str, tuple[int, int, dict]] = {}

    @property
    def drafts_dir(self) -> Path:
        return self.data_dir / "drafts"

    def _read_draft_cached(self, path: Path) -> dict | None:
        try:
            stat = path.stat()
            if not path.is_file() or stat.st_size > MAX_JSON_BYTES:
                return None
            key = path.name
            cached = self._cache.get(key)
            if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
                return cached[2]
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return None
            fields = data.get("fields")
            if not isinstance(fields, dict):
                return None
            if "reference_id" not in fields and isinstance(data.get("ocr_text"), str):
                fields = dict(fields)
                fields["reference_id"] = parse_dat_text(data["ocr_text"]).get("reference_id", "")
                data = {**data, "fields": fields}
            self._cache[key] = (stat.st_mtime_ns, stat.st_size, data)
            return data
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return None

    def list_records(self, reference: str = "", exclude_id: str | None = None) -> list[tuple[Path, dict]]:
        if not self.drafts_dir.is_dir():
            self._cache.clear()
            return []
        seen_names: set[str] = set()
        records: list[tuple[Path, dict]] = []
        ref_folded = reference.strip().casefold()
        for path in self.drafts_dir.glob("*.json"):
            seen_names.add(path.name)
            data = self._read_draft_cached(path)
            if data is None:
                continue
            if ref_folded:
                if exclude_id and data.get("id") == exclude_id:
                    continue
                draft_ref = str(data["fields"].get("reference_id", "")).strip().casefold()
                if draft_ref != ref_folded:
                    continue
            records.append((path, data))
        for stale_key in list(self._cache):
            if stale_key not in seen_names:
                self._cache.pop(stale_key, None)
        return sorted(records, key=lambda pair: str(pair[1].get("saved_at", "")), reverse=True)

    def save(
        self,
        *,
        fields: dict,
        ocr_text: str,
        source_name: str,
        manual_keys: set[str],
        draft_id: str | None = None,
    ) -> str:
        identity = draft_id if is_valid_draft_id(draft_id) else uuid.uuid4().hex
        data = {
            "version": 1,
            "id": identity,
            "saved_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "fields": fields,
            "ocr_text": ocr_text,
            "source_name": source_name,
            "manual_keys": sorted(manual_keys),
        }
        path = self.drafts_dir / f"{identity}.json"
        write_json_atomic(path, data, indent=2)
        try:
            stat = path.stat()
            self._cache[path.name] = (stat.st_mtime_ns, stat.st_size, data)
        except OSError:
            self._cache.pop(path.name, None)
        return identity

    def delete(self, path: Path) -> bool:
        try:
            resolved = path.resolve()
            if resolved.parent != self.drafts_dir.resolve():
                return False
            resolved.unlink(missing_ok=True)
            self._cache.pop(path.name, None)
            return True
        except OSError:
            return False


def _csv_safe(value: object) -> str:
    """Neutralize spreadsheet formula injection (=, +, -, @, tab, CR) on CSV export."""
    text = str(value or "")
    stripped = text.lstrip()
    if text[:1] in ("=", "+", "-", "@", "\t", "\r") or stripped[:1] in ("=", "+", "-", "@"):
        return "'" + text
    return text


class HistoryStore:
    """Local log of explicitly copied offers with safe CSV export."""

    def __init__(self, data_dir: Path, max_entries: int = 200):
        self.data_dir = Path(data_dir)
        self.max_entries = max(1, int(max_entries))

    @property
    def path(self) -> Path:
        return self.data_dir / "copy_history.json"

    def list_entries(self) -> list[dict]:
        return self._read_entries() or []

    def _read_entries(self) -> list[dict] | None:
        # Do not overwrite unreadable history with a new one-entry file.
        if not self.path.exists():
            return []
        data = read_json_safe(self.path)
        if not isinstance(data, list):
            return None
        result = []
        for item in data:
            if not isinstance(item, dict):
                continue
            fields = item.get("fields")
            offer_text = item.get("offer_text")
            if isinstance(fields, dict) and isinstance(offer_text, str):
                result.append(item)
            if len(result) >= self.max_entries:
                break
        return result

    def _save_entries(self, entries: list[dict]) -> bool:
        try:
            write_json_atomic(self.path, entries[: self.max_entries], indent=2)
            return True
        except OSError:
            return False

    def record(self, fields: dict, offer_text: str) -> dict | None:
        entries = self._read_entries()
        if entries is None:
            return None
        now = datetime.datetime.now().isoformat(timespec="seconds")
        clean_fields = {str(k): str(v) for k, v in fields.items()}
        if entries and entries[0].get("offer_text") == offer_text:
            updated = {**entries[0], "copied_at": now, "fields": clean_fields}
            entries[0] = updated
            return updated if self._save_entries(entries) else None
        entry = {
            "id": uuid.uuid4().hex,
            "copied_at": now,
            "fields": clean_fields,
            "offer_text": offer_text,
        }
        entries.insert(0, entry)
        return entry if self._save_entries(entries) else None

    def delete_entry(self, entry_id: str) -> bool:
        existing = self._read_entries()
        if existing is None:
            return False
        entries = [entry for entry in existing if entry.get("id") != entry_id]
        return self._save_entries(entries)

    def clear(self) -> bool:
        try:
            self.path.unlink(missing_ok=True)
            return True
        except OSError:
            return False

    @staticmethod
    def export_csv(entries: list[dict], target_path: Path) -> None:
        headers = [
            "Copied At", "PU Location", "PU Day", "PU Time",
            "DEL Location", "DEL Day", "DEL Time", "Weight", "Commodity",
            "Deadhead", "Loaded Miles", "Total Miles", "Rate", "Max Rate", "Reference ID",
        ]
        target_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".history-", suffix=".csv.tmp", dir=str(target_path.parent))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(headers)
                for entry in entries:
                    f = entry.get("fields", {})
                    try:
                        total = total_miles(f)
                        total_str = format(total, "f") if total is not None else ""
                    except ValueError:
                        total_str = ""
                    row = [
                        entry.get("copied_at", ""),
                        f.get("pu_location", ""), f.get("pu_day", ""), f.get("pu_time", ""),
                        f.get("del_location", ""), f.get("del_day", ""), f.get("del_time", ""),
                        f.get("weight", ""), f.get("commodity", ""),
                        f.get("deadhead", ""), f.get("miles", ""), total_str,
                        f.get("rate", ""), f.get("max_rate", ""), f.get("reference_id", ""),
                    ]
                    writer.writerow([_csv_safe(cell) for cell in row])
                handle.flush()
            os.replace(tmp_path, target_path)
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
