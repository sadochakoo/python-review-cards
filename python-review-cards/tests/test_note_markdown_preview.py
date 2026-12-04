"""Smoke tests for Typora-tolerant note Markdown preview."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.note_edit import (  # noqa: E402
    render_note_markdown,
    tolerant_markdown_source,
)

# Screenshot sample from internal/markdown-preview-bug.png
SCREENSHOT_MD = """#### gmtime
time.gmtime(secs)将一个以秒为单位的时间
戳转换为一个包含年、月、日、时、分、秒
等信息的 **time.struct_time ** 对象

`secs (可选) : 一个表示秒数的 int 或 float
类型的时间戳。

如果不提供此参数或传入 None, 函数会默认
使用 time.time() 的返回值，即获取当前的
"""


class NoteMarkdownPreviewTests(unittest.TestCase):
    def test_screenshot_sample_keeps_struct_time_and_chinese(self) -> None:
        html = render_note_markdown(SCREENSHOT_MD)
        self.assertIn("struct_time", html)
        self.assertIn("对象", html)
        self.assertIn("等信息", html)
        self.assertIn("时间戳", html)
        self.assertIn("返回值", html)
        # Imperfect bold must become real <strong>, not literal **
        self.assertIn("<strong>time.struct_time</strong>", html)
        self.assertNotIn("**time.struct_time", html)

    def test_soft_wrapped_chinese_joins_continuously(self) -> None:
        html = render_note_markdown(SCREENSHOT_MD)
        # Soft wraps should not become mid-sentence <br> inside the first prose para
        # (heading may still be separate). Expect joined prose containing both halves.
        self.assertIn("以秒为单位的时间戳转换", html.replace("\n", ""))
        self.assertIn("时、分、秒等信息的", html.replace("\n", ""))

    def test_unclosed_tick_does_not_drop_following_chinese(self) -> None:
        md = "`secs (可选) : float\n类型的时间戳。\n\n下一段还在"
        html = render_note_markdown(md)
        self.assertIn("类型的时间戳", html)
        self.assertIn("下一段还在", html)
        self.assertIn("<code>", html)

    def test_tolerant_source_normalizes_spaced_bold(self) -> None:
        src = tolerant_markdown_source("见 **time.struct_time ** 对象")
        self.assertIn("**time.struct_time**", src)
        self.assertNotIn("**time.struct_time **", src)


if __name__ == "__main__":
    unittest.main()
