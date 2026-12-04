"""User-data merge + durable canonical store (no Qt)."""

from __future__ import annotations

import json
from pathlib import Path

from app import user_data as ud


def test_merge_prefers_longer_values_and_richest_last(tmp_path, monkeypatch):
    a = {
        "notes": {"c1": "short", "c2": "aaaa"},
        "marks": {"c1": "red"},
        "drafts": {},
        "last_card_id": "c1",
        "last_deck_path": "A",
    }
    b = {
        "notes": {"c1": "much longer note text", "c3": "only-b"},
        "marks": {"c1": "blue", "c3": "green"},
        "drafts": {"c3": "print(1)"},
        "last_card_id": "c3",
        "last_deck_path": "B",
    }
    merged = ud.merge_user_data(a, b)
    assert merged["notes"]["c1"] == "much longer note text"
    assert merged["notes"]["c2"] == "aaaa"
    assert merged["notes"]["c3"] == "only-b"
    assert merged["marks"]["c1"] == "blue"
    assert merged["drafts"]["c3"] == "print(1)"
    # b is richer overall → last_* from b
    assert merged["last_card_id"] == "c3"
    assert merged["last_deck_path"] == "B"


def test_load_restores_portable_from_durable_mirror(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    durable_dir = tmp_path / "AppData" / "PythonReviewCards"
    durable_dir.mkdir(parents=True)

    rich = {
        "notes": {"ppt-1": "重要注解"},
        "marks": {"ppt-1": "yellow"},
        "drafts": {"ppt-1": "x=1"},
        "last_card_id": "ppt-1",
        "last_deck_path": str(tmp_path / "deck"),
    }
    (durable_dir / "card-user-data.json").write_text(
        json.dumps(rich, ensure_ascii=False), encoding="utf-8"
    )
    # Portable wiped (as after a careless ship)
    (runtime / "card-user-data.json").write_text(
        json.dumps(
            {
                "notes": {},
                "marks": {},
                "drafts": {},
                "last_card_id": None,
                "last_deck_path": None,
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(ud, "runtime_dir", lambda: runtime)
    monkeypatch.setattr(ud, "durable_user_data_dir", lambda: durable_dir)

    loaded = ud.load_user_data()
    assert loaded["notes"]["ppt-1"] == "重要注解"
    assert loaded["marks"]["ppt-1"] == "yellow"
    assert loaded["last_card_id"] == "ppt-1"

    portable = json.loads((runtime / "card-user-data.json").read_text(encoding="utf-8"))
    assert portable["notes"]["ppt-1"] == "重要注解"


def test_save_writes_durable_first_and_both_paths(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    durable_dir = tmp_path / "durable"
    monkeypatch.setattr(ud, "runtime_dir", lambda: runtime)
    monkeypatch.setattr(ud, "durable_user_data_dir", lambda: durable_dir)

    payload = {
        "notes": {"a": "n"},
        "marks": {"a": "red"},
        "drafts": {},
        "last_card_id": "a",
        "last_deck_path": None,
    }
    ud.save_user_data(payload)
    assert (runtime / "card-user-data.json").is_file()
    assert (durable_dir / "card-user-data.json").is_file()
    assert json.loads((durable_dir / "card-user-data.json").read_text(encoding="utf-8"))[
        "notes"
    ]["a"] == "n"


def test_save_does_not_shrink_richer_disk(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    durable_dir = tmp_path / "durable"
    runtime.mkdir()
    durable_dir.mkdir()
    monkeypatch.setattr(ud, "runtime_dir", lambda: runtime)
    monkeypatch.setattr(ud, "durable_user_data_dir", lambda: durable_dir)

    rich = {
        "notes": {"c1": "long note kept on disk"},
        "marks": {"c1": "red", "c2": "yellow"},
        "drafts": {"c1": "code"},
        "last_card_id": "c1",
        "last_deck_path": None,
    }
    (durable_dir / "card-user-data.json").write_text(
        json.dumps(rich, ensure_ascii=False), encoding="utf-8"
    )

    # Poorer in-memory save (simulates rollback after wipe) must not erase notes.
    poor = {
        "notes": {},
        "marks": {"c1": "red"},
        "drafts": {},
        "last_card_id": "c9",
        "last_deck_path": None,
    }
    ud.save_user_data(poor)
    durable = json.loads((durable_dir / "card-user-data.json").read_text(encoding="utf-8"))
    assert durable["notes"]["c1"] == "long note kept on disk"
    assert durable["marks"]["c2"] == "yellow"
    # Active session last_card_id still applied
    assert durable["last_card_id"] == "c9"
