from __future__ import annotations

import re
from pathlib import Path

import yaml

from .models import Card, CardType, TestCase

FRONT_MATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n(.*)\Z", re.DOTALL)
SECTION_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
# Do not use \s between number and name — \s matches newlines and would swallow the next line.
TEST_CASE_RE = re.compile(r"^###[ \t]+(\d+)(?:[ \t]+(.+?))?[ \t]*$", re.MULTILINE)
CODE_FENCE_RE = re.compile(r"```(?:python)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
# e.g. 001-intro.md, 12_foo.md, 3.topic.md → numeric prefix for deck order
FILENAME_PREFIX_RE = re.compile(r"^(\d+)")
# Skip historical / archive trees under a parent import (rglob would otherwise
# load duplicate ids and surface stale prompts).
_SKIP_DIR_MARKERS = ("before-chapter-renaming",)


def _coerce_yaml_str(raw) -> str:
    """Turn a YAML scalar (or colon-split mapping) into a display string."""
    if raw is None:
        return ""
    if isinstance(raw, dict):
        parts: list[str] = []
        for key, val in raw.items():
            if val is None:
                parts.append(str(key))
            else:
                parts.append(f"{key}:{val}")
        return " ".join(parts).strip()
    if isinstance(raw, (list, tuple)):
        return " ".join(str(x) for x in raw).strip()
    text = str(raw).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text


def _normalize_key(heading: str) -> str:
    key = heading.strip().lower()
    aliases = {
        "题目": "prompt",
        "问题": "prompt",
        "描述": "prompt",
        "problem": "prompt",
        "prompt": "prompt",
        "输入说明": "input_spec",
        "输入": "input_spec",
        "input": "input_spec",
        "输出说明": "output_spec",
        "输出": "output_spec",
        "output": "output_spec",
        "测试点": "tests",
        "测试用例": "tests",
        "tests": "tests",
        "test cases": "tests",
        "参考答案": "answer",
        "答案": "answer",
        "answer": "answer",
        "solution": "answer",
        "初始代码": "starter",
        "模板": "starter",
        "starter": "starter",
        "template": "starter",
    }
    return aliases.get(key, key)


def _split_sections(body: str) -> dict[str, str]:
    matches = list(SECTION_RE.finditer(body))
    if not matches:
        return {"prompt": body.strip()}

    sections: dict[str, str] = {}
    for i, match in enumerate(matches):
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        key = _normalize_key(match.group(1))
        sections[key] = body[start:end].strip()
    return sections


def _extract_field(block: str, field_name: str) -> str:
    """Parse `stdin: |` / `stdout: |` literal blocks (and plain one-line values)."""
    pattern = re.compile(
        rf"^{field_name}[ \t]*:[ \t]*(?:\|[ \t]*)?(?:\n|(?=\S)|$)(.*?)(?=^(?:stdin|stdout)[ \t]*:|\Z)",
        re.MULTILINE | re.DOTALL | re.IGNORECASE,
    )
    match = pattern.search(block)
    if not match:
        return ""
    value = match.group(1)
    lines = value.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return ""
    # Drop YAML block indentation (common 2-space indent under stdin/stdout)
    indents = [len(line) - len(line.lstrip(" ")) for line in lines if line.strip()]
    min_indent = min(indents) if indents else 0
    cleaned = "\n".join(
        line[min_indent:] if len(line) >= min_indent else line for line in lines
    )
    return cleaned


def _parse_tests(section: str) -> list[TestCase]:
    if not section.strip():
        return []

    matches = list(TEST_CASE_RE.finditer(section))
    if not matches:
        # Single anonymous case with stdin/stdout at top level
        stdin = _extract_field(section, "stdin")
        stdout = _extract_field(section, "stdout")
        if stdin or stdout:
            return [TestCase(index=1, stdin=stdin, stdout=stdout, name="1")]
        return []

    tests: list[TestCase] = []
    for i, match in enumerate(matches):
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(section)
        block = section[start:end]
        index = int(match.group(1))
        raw_name = match.group(2) or ""
        name = raw_name.strip() or str(index)
        tests.append(
            TestCase(
                index=index,
                name=name,
                stdin=_extract_field(block, "stdin"),
                stdout=_extract_field(block, "stdout"),
            )
        )
    return tests


def _extract_code(section: str) -> str:
    if not section:
        return ""
    match = CODE_FENCE_RE.search(section)
    if match:
        return match.group(1).rstrip("\n")
    return section.strip()


def parse_markdown(text: str, source_path: Path | None = None) -> Card:
    text = text.lstrip("\ufeff")
    fm_match = FRONT_MATTER_RE.match(text)
    if not fm_match:
        raise ValueError("缺少 YAML front matter（文件应以 --- 开头）")

    meta = yaml.safe_load(fm_match.group(1)) or {}
    if not isinstance(meta, dict):
        raise ValueError("front matter 必须是 YAML 映射")

    card_id = str(meta.get("id") or "").strip()
    if not card_id:
        if source_path is not None:
            card_id = source_path.stem
        else:
            raise ValueError("缺少 id 字段")

    raw_type = str(meta.get("type", "oj")).strip().lower()
    try:
        card_type = CardType(raw_type)
    except ValueError as exc:
        raise ValueError(f"未知 type: {raw_type!r}，应为 oj 或 lib") from exc

    title = _coerce_yaml_str(meta.get("title")) or card_id
    topic_title = _coerce_yaml_str(meta.get("topic_title"))
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    elif not isinstance(tags, list):
        tags = [str(tags)]
    else:
        tags = [str(t) for t in tags]

    timeout = float(meta.get("timeout", meta.get("timeout_sec", 2.0)))

    order: int | None = None
    if "order" in meta and meta.get("order") is not None:
        try:
            order = int(meta.get("order"))
        except (TypeError, ValueError):
            order = None

    deck_rev = 0
    if meta.get("deck_rev") is not None:
        try:
            deck_rev = int(meta.get("deck_rev"))
        except (TypeError, ValueError):
            deck_rev = 0

    sections = _split_sections(fm_match.group(2))
    tests = _parse_tests(sections.get("tests", "")) if card_type == CardType.OJ else []

    return Card(
        id=card_id,
        type=card_type,
        title=title,
        tags=tags,
        prompt_md=sections.get("prompt", ""),
        input_spec=sections.get("input_spec", ""),
        output_spec=sections.get("output_spec", ""),
        tests=tests,
        answer=_extract_code(sections.get("answer", "")),
        starter=_extract_code(sections.get("starter", "")),
        source_path=source_path,
        timeout_sec=timeout,
        order=order,
        deck_rev=deck_rev,
        topic_title=topic_title,
    )


def _filename_numeric_prefix(path: Path | None) -> int | None:
    if path is None:
        return None
    match = FILENAME_PREFIX_RE.match(path.stem)
    if not match:
        return None
    return int(match.group(1))


def card_sort_key(card: Card) -> tuple:
    """
    Folder load order:
    1) numeric filename prefix (001-xxx.md) — preferred for PPT decks
    2) front-matter ``order`` when present
    3) stable name: source filename, then id
    """
    prefix = _filename_numeric_prefix(card.source_path)
    if prefix is not None:
        name = (card.source_path.name if card.source_path else card.id).lower()
        return (0, prefix, name, card.id)
    if card.order is not None:
        name = (card.source_path.name if card.source_path else card.id).lower()
        return (1, card.order, name, card.id)
    name = (card.source_path.name if card.source_path else card.id).lower()
    return (2, 0, name, card.id)


def sort_cards(cards: list[Card]) -> list[Card]:
    return sorted(cards, key=card_sort_key)


def _is_skipped_card_path(file: Path, root: Path) -> bool:
    """Ignore archive / pre-rename trees when importing a parent folder."""
    try:
        rel_parts = file.relative_to(root).parts
    except ValueError:
        rel_parts = file.parts
    # Directory segments only (exclude the filename itself).
    for part in rel_parts[:-1]:
        lower = part.lower()
        if lower.startswith("_archive"):
            return True
        if any(marker in lower for marker in _SKIP_DIR_MARKERS):
            return True
    return False


def _prefer_newer_duplicate(existing: Card, candidate: Card) -> Card:
    """When the same id appears twice, keep the higher deck_rev (then newer mtime)."""
    if candidate.deck_rev != existing.deck_rev:
        return candidate if candidate.deck_rev > existing.deck_rev else existing
    existing_mtime = 0.0
    candidate_mtime = 0.0
    if existing.source_path is not None and existing.source_path.exists():
        existing_mtime = existing.source_path.stat().st_mtime
    if candidate.source_path is not None and candidate.source_path.exists():
        candidate_mtime = candidate.source_path.stat().st_mtime
    return candidate if candidate_mtime >= existing_mtime else existing


def dedupe_cards_by_id(cards: list[Card]) -> list[Card]:
    """Collapse duplicate ids, preferring higher ``deck_rev``."""
    by_id: dict[str, Card] = {}
    order_ids: list[str] = []
    for card in cards:
        prev = by_id.get(card.id)
        if prev is None:
            by_id[card.id] = card
            order_ids.append(card.id)
            continue
        by_id[card.id] = _prefer_newer_duplicate(prev, card)
    return [by_id[i] for i in order_ids]


def load_card_file(path: Path) -> Card:
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    return parse_markdown(text, source_path=path)


def load_cards_from_path(path: Path) -> list[Card]:
    path = Path(path)
    if path.is_file():
        if path.suffix.lower() != ".md":
            raise ValueError(f"不是 Markdown 文件: {path}")
        return [load_card_file(path)]

    if path.is_dir():
        # Collect then sort by deck rules (prefix / order / name), not by id
        files = sorted(path.rglob("*.md"), key=lambda p: p.as_posix().lower())
        cards: list[Card] = []
        errors: list[str] = []
        for file in files:
            if _is_skipped_card_path(file, path):
                continue
            try:
                cards.append(load_card_file(file))
            except Exception as exc:  # noqa: BLE001 — collect all parse errors
                errors.append(f"{file.name}: {exc}")
        if not cards and errors:
            raise ValueError("导入失败:\n" + "\n".join(errors))
        return sort_cards(dedupe_cards_by_id(cards))

    raise FileNotFoundError(f"路径不存在: {path}")
