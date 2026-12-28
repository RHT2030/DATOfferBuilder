"""Tests for atomic JSON persistence, DraftStore caching, HistoryStore CSV export, and safety guards."""

import os
from pathlib import Path

from storage import (
    MAX_JSON_BYTES,
    DraftStore,
    HistoryStore,
    is_valid_draft_id,
    read_json_safe,
    sanitize_insights,
    sweep_orphaned_temp_dirs,
    write_json_atomic,
)


def test_portable_and_store_data_are_separate(tmp_path, monkeypatch):
    import storage

    root = tmp_path / "install"
    local = tmp_path / "LocalState"
    monkeypatch.setattr(storage, "_package_local_folder", lambda: None)
    assert storage.default_data_dir(root) == root / "data"
    monkeypatch.setattr(storage, "_package_local_folder", lambda: local)
    target = storage.default_data_dir(root) / "session.json"
    storage.write_json_atomic(target, {"ok": True})
    assert storage.read_json_safe(local / "data" / "session.json") == {"ok": True}
    assert not root.exists()


def test_read_json_safe_rejects_oversized_and_corrupt_files(tmp_path):
    big = tmp_path / "big.json"
    big.write_bytes(b"{" + b" " * (MAX_JSON_BYTES + 10) + b"}")
    assert read_json_safe(big) is None

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert read_json_safe(bad) is None

    good = tmp_path / "good.json"
    write_json_atomic(good, {"ok": True})
    assert read_json_safe(good) == {"ok": True}


def test_draft_store_caches_by_mtime_and_validates_paths(tmp_path):
    store = DraftStore(tmp_path)
    assert is_valid_draft_id("a" * 32)
    assert not is_valid_draft_id("../escape")

    # Even if an invalid draft_id is passed, save() generates a safe 32-hex ID inside drafts/.
    draft_id = store.save(
        fields={"pu_location": "Atlanta, GA", "reference_id": "R-10"},
        ocr_text="Atlanta, GA",
        source_name="test.png",
        manual_keys={"pu_location"},
        draft_id="../outside",
    )
    assert is_valid_draft_id(draft_id)
    assert (tmp_path / "drafts" / f"{draft_id}.json").is_file()

    records = store.list_records()
    assert len(records) == 1
    # Second call uses cache; deleting via outside path is blocked.
    assert not store.delete(tmp_path / "outside.json")
    assert store.delete(records[0][0])
    assert store.list_records() == []


def test_history_store_records_dedups_and_neutralizes_csv_formulas(tmp_path):
    history = HistoryStore(tmp_path, max_entries=3)
    fields = {
        "pu_location": "Atlanta, GA",
        "del_location": "=cmd|' /C calc'!A0",
        "commodity": "+SUM(1,2)",
        "rate": "1500",
        "max_rate": "1700",
        "deadhead": "10",
        "miles": "100",
        "reference_id": "@evil",
    }
    history.record(fields, "Offer 1")
    history.record(fields, "Offer 1")
    assert len(history.list_entries()) == 1

    for idx in range(2, 6):
        history.record({**fields, "rate": str(1500 + idx)}, f"Offer {idx}")
    entries = history.list_entries()
    assert len(entries) == 3

    csv_path = tmp_path / "export.csv"
    history.export_csv(entries, csv_path)
    text = csv_path.read_text(encoding="utf-8-sig")
    assert "'=cmd|' /C calc'!A0" in text
    assert "'+SUM(1,2)" in text
    assert "'@evil" in text


def test_sanitize_insights_and_sweep_orphans(tmp_path):
    cleaned = sanitize_insights({
        "equipment": "  Full   53 ft  Van  ",
        "comments": "x" * 3000,
        "alerts": [f"Alert {i}" for i in range(25)],
        "phones": ["(404) 555-0112"] * 10,
        "emails": ["a@example.org"] * 10,
    })
    assert cleaned["equipment"] == "Full 53 ft Van"
    assert len(cleaned["comments"]) == 2000
    assert len(cleaned["alerts"]) == 16
    assert len(cleaned["phones"]) == 6
    assert len(cleaned["emails"]) == 6

    stale = tmp_path / "dat-offer-old"
    fresh = tmp_path / "dat-offer-fresh"
    stale.mkdir()
    fresh.mkdir()
    old_time = 1_000_000.0
    os.utime(stale, (old_time, old_time))
    removed = sweep_orphaned_temp_dirs(tmp_path, min_age_seconds=300.0)
    assert removed == 1
    assert not stale.exists()
    assert fresh.exists()


def test_deep_json_is_skipped(tmp_path):
    store = DraftStore(tmp_path)
    store.drafts_dir.mkdir()
    bad = store.drafts_dir / 'broken.json'
    bad.write_text('[' * 1500 + ']' * 1500, encoding='utf-8')
    assert read_json_safe(bad) is None
    assert store.list_records() == []


def test_history_does_not_replace_unreadable_content(tmp_path):
    store = HistoryStore(tmp_path)
    store.path.write_text('broken', encoding='utf-8')
    assert store.record({}, 'New copy') is None
    assert not store.delete_entry('not-found')
    assert store.path.read_text('utf-8') == 'broken'


def test_oversized_write_preserves_previous_record(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr('storage.MAX_JSON_BYTES', 120)
    path = tmp_path / 'data.json'
    write_json_atomic(path, {'old': True})
    with pytest.raises(OSError):
        write_json_atomic(path, {'new': 'x' * 200})
    assert read_json_safe(path) == {'old': True}
