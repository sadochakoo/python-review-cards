from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class CardType(str, Enum):
    OJ = "oj"
    LIB = "lib"


@dataclass
class TestCase:
    index: int
    stdin: str
    stdout: str
    name: str = ""


@dataclass
class Card:
    id: str
    type: CardType
    title: str
    tags: list[str] = field(default_factory=list)
    prompt_md: str = ""
    input_spec: str = ""
    output_spec: str = ""
    tests: list[TestCase] = field(default_factory=list)
    answer: str = ""
    starter: str = ""
    source_path: Path | None = None
    timeout_sec: float = 2.0
    # Optional explicit deck order from front matter (used when filename has no numeric prefix)
    order: int | None = None
    # Optional revision from front matter; used to prefer newer copies when ids collide
    deck_rev: int = 0
    # Optional human topic (e.g. API name / 微实例名); shown with chapter-OJ/LIB index
    topic_title: str = ""

    @property
    def display_title(self) -> str:
        base = (self.title or self.id).strip()
        topic = (self.topic_title or "").strip()
        if topic and topic not in base:
            return f"{base} {topic}"
        return base
