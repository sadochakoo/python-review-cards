"""Persist per-card color marks, notes, and editor drafts.

Canonical store (survives rebuilds / ``runtime/`` wipes)::

    %LOCALAPPDATA%/PythonReviewCards/card-user-data.json   (Windows)
    ~/.local/share/PythonReviewCards/card-user-data.json   (else)

Portable mirror (next to the exe; convenient for USB copies)::

    <exe_dir or project_root>/runtime/card-user-data.json

Load merges durable + portable (per-key, longer value wins). Save writes
durable first, then the portable mirror. Never shrink on-disk data: every
save re-merges with whatever files already exist.

Ship/rebuild must never replace ``card-user-data.json`` with empty/stock
from dist — only copy exe / ``_internal``. Prefer
``scripts\\ship_to_desktop.bat``.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from .runtime_env import runtime_dir

_USER_DATA_FILE = "card-user-data.json"
_APP_DATA_DIR_NAME = "PythonReviewCards"

# F1–F5 color keys (stable ids used in JSON + UI)
COLOR_KEYS: tuple[str, ...] = ("red", "yellow", "blue", "green", "purple")

COLOR_LABELS: dict[str, str] = {
    "red": "红",
    "yellow": "黄",
    "blue": "蓝",
    "green": "绿",
    "purple": "紫",
}

# Accent + light tint for list items
COLOR_STYLES: dict[str, tuple[str, str]] = {
    "red": ("#e53935", "#ffebee"),
    "yellow": ("#f9a825", "#fff8e1"),
    "blue": ("#1e88e5", "#e3f2fd"),
    "green": ("#43a047", "#e8f5e9"),
    "purple": ("#8e24aa", "#f3e5f5"),
}


def user_data_path() -> Path:
    """Portable mirror next to the running exe (or project root) under runtime/."""
    return runtime_dir() / _USER_DATA_FILE


def durable_user_data_dir() -> Path:
    """Well-known per-user directory that rebuilds do not wipe. Canonical store."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / _APP_DATA_DIR_NAME
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / _APP_DATA_DIR_NAME
    return Path.home() / ".local" / "share" / _APP_DATA_DIR_NAME


def durable_user_data_path() -> Path:
    """Canonical user-data JSON path (AppData on Windows)."""
    return durable_user_data_dir() / _USER_DATA_FILE


def _empty_user_data() -> dict:
    return {
        "marks": {},
        "notes": {},
        "drafts": {},
        "last_card_id": None,
        "last_deck_path": None,
    }


def _score(data: dict) -> tuple[int, int, int, int]:
    notes = data.get("notes") or {}
    marks = data.get("marks") or {}
    drafts = data.get("drafts") or {}
    note_chars = sum(len(str(v)) for v in notes.values())
    return (len(notes), len(marks), len(drafts), note_chars)


def _read_raw(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _normalize(data: dict | None) -> dict:
    if not data:
        return _empty_user_data()
    marks = data.get("marks") if isinstance(data.get("marks"), dict) else {}
    notes = data.get("notes") if isinstance(data.get("notes"), dict) else {}
    drafts = data.get("drafts") if isinstance(data.get("drafts"), dict) else {}
    last_card_id = data.get("last_card_id")
    if last_card_id is not None:
        last_card_id = str(last_card_id)
    last_deck_path = data.get("last_deck_path")
    if last_deck_path is not None:
        last_deck_path = str(last_deck_path)
    return {
        "marks": {str(k): str(v) for k, v in marks.items() if v in COLOR_STYLES},
        "notes": {str(k): str(v) for k, v in notes.items()},
        "drafts": {str(k): str(v) for k, v in drafts.items()},
        "last_card_id": last_card_id,
        "last_deck_path": last_deck_path,
    }


def merge_user_data(*sources: dict | None) -> dict:
    """Union maps; for colliding keys keep the longer string. last_* from richest source."""
    out = _empty_user_data()
    best: dict | None = None
    best_score = (-1, -1, -1, -1)
    for raw in sources:
        data = _normalize(raw)
        score = _score(data)
        if score > best_score:
            best_score = score
            best = data
        for section in ("notes", "marks", "drafts"):
            for key, value in data[section].items():
                cur = out[section].get(key)
                if cur is None or len(str(value)) > len(str(cur)):
                    out[section][key] = value
    if best is not None:
        out["last_card_id"] = best.get("last_card_id")
        out["last_deck_path"] = best.get("last_deck_path")
    return out


def _payload_dict(data: dict) -> dict:
    return {
        "marks": data.get("marks") or {},
        "notes": data.get("notes") or {},
        "drafts": data.get("drafts") or {},
        "last_card_id": data.get("last_card_id"),
        "last_deck_path": data.get("last_deck_path"),
    }


def load_user_data() -> dict:
    portable = _read_raw(user_data_path())
    durable = _read_raw(durable_user_data_path())
    merged = merge_user_data(portable, durable)
    # If either side is poorer/missing, heal both from the merge.
    need_heal = False
    for raw in (portable, durable):
        if raw is None or _score(_normalize(raw)) < _score(merged):
            need_heal = True
            break
    if need_heal and _score(merged) > (0, 0, 0, 0):
        try:
            save_user_data(merged, merge_disk=False)
        except OSError:
            pass
    return merged


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def save_user_data(data: dict, *, merge_disk: bool = True) -> None:
    """
    Persist user data.

    ``merge_disk=True`` (default) re-unions with on-disk copies first so a
    poorer in-memory snapshot cannot wipe a richer file (e.g. after a ship
    that deleted ``runtime/card-user-data.json`` while AppData still had
    notes, or vice versa). Session ``last_card_id`` / ``last_deck_path`` from
    ``data`` win when set.
    """
    incoming = _normalize(data)
    if merge_disk:
        disk = merge_user_data(
            _read_raw(user_data_path()),
            _read_raw(durable_user_data_path()),
        )
        out = merge_user_data(disk, incoming)
        if incoming.get("last_card_id") is not None:
            out["last_card_id"] = incoming["last_card_id"]
        if incoming.get("last_deck_path") is not None:
            out["last_deck_path"] = incoming["last_deck_path"]
    else:
        out = incoming

    payload = _payload_dict(out)

    # Canonical durable first — survives runtime folder replacement.
    durable = durable_user_data_path()
    _write_json(durable, payload)

    # Portable mirror (best-effort; may fail on read-only media).
    try:
        _write_json(user_data_path(), payload)
    except OSError:
        pass


def migrate_user_data_files(extra_sources: list[Path] | None = None) -> dict:
    """
    One-shot recovery: merge portable + durable + any extra JSON paths, then save.
    Does not delete source files.
    """
    sources: list[dict | None] = [
        _read_raw(user_data_path()),
        _read_raw(durable_user_data_path()),
    ]
    for path in extra_sources or []:
        sources.append(_read_raw(Path(path)))
    merged = merge_user_data(*sources)
    save_user_data(merged, merge_disk=False)
    return merged


def copy_notes_images_into_runtime(source_roots: list[Path]) -> int:
    """Copy missing/newer note image files into runtime/notes-images. Returns files copied."""
    dest_root = runtime_dir() / "notes-images"
    copied = 0
    for root in source_roots:
        src = Path(root)
        if src.name != "notes-images":
            candidate = src / "notes-images"
            if candidate.is_dir():
                src = candidate
        if not src.is_dir():
            continue
        for file in src.rglob("*"):
            if not file.is_file():
                continue
            rel = file.relative_to(src)
            dest = dest_root / rel
            if dest.is_file() and dest.stat().st_size >= file.stat().st_size:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, dest)
            copied += 1
    return copied


class UserDataStore:
    """In-memory cache with write-through JSON persistence."""

    def __init__(self) -> None:
        self._data = load_user_data()

    def reload(self) -> None:
        self._data = load_user_data()

    def get_mark(self, card_id: str) -> str | None:
        mark = self._data["marks"].get(card_id)
        return mark if mark in COLOR_STYLES else None

    def set_mark(self, card_id: str, color: str | None) -> None:
        if color is None or color not in COLOR_STYLES:
            self._data["marks"].pop(card_id, None)
        else:
            self._data["marks"][card_id] = color
        save_user_data(self._data)

    def get_note(self, card_id: str) -> str:
        return self._data["notes"].get(card_id, "")

    def set_note(self, card_id: str, text: str) -> None:
        text = text if text is not None else ""
        if not text.strip():
            self._data["notes"].pop(card_id, None)
        else:
            self._data["notes"][card_id] = text
        save_user_data(self._data)

    def get_draft(self, card_id: str) -> str | None:
        """Return saved editor draft, or None if none stored."""
        if card_id not in self._data["drafts"]:
            return None
        return self._data["drafts"][card_id]

    def set_draft(self, card_id: str, code: str | None) -> None:
        """Persist unfinished editor code. Pass None to clear."""
        if code is None:
            self._data["drafts"].pop(card_id, None)
        else:
            self._data["drafts"][card_id] = code
        save_user_data(self._data)

    def clear_draft(self, card_id: str) -> None:
        self.set_draft(card_id, None)

    def get_last_card_id(self) -> str | None:
        return self._data.get("last_card_id")

    def set_last_card_id(self, card_id: str | None) -> None:
        self._data["last_card_id"] = card_id
        save_user_data(self._data)

    def get_last_deck_path(self) -> str | None:
        return self._data.get("last_deck_path")

    def set_last_deck_path(self, path: str | None) -> None:
        self._data["last_deck_path"] = path
        save_user_data(self._data)
