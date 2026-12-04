#!/usr/bin/env python3
"""Python 复习卡片 — 入口."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow `python main.py` from project root without install
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.runtime_env import (  # noqa: E402
    curated_packages_summary,
    project_root,
    runtime_python_path,
    setup_runtime,
)
from app.main_window import run_app  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Python 复习卡片桌面应用")
    parser.add_argument(
        "path",
        nargs="?",
        default=None,
        help="启动时导入的 Markdown 文件或文件夹（可选）",
    )
    parser.add_argument(
        "--samples",
        action="store_true",
        help="启动时加载内置 samples/ 示例题",
    )
    parser.add_argument(
        "--setup-runtime",
        action="store_true",
        help="创建/刷新 runtime/venv，并安装课程常用库（numpy 等）",
    )
    args = parser.parse_args()

    if args.setup_runtime:
        print("正在配置用户代码运行环境（runtime/venv）…")
        print(f"依赖清单: {project_root() / 'runtime' / 'requirements-runtime.txt'}")
        print(f"预装包: {curated_packages_summary()}")
        exe = setup_runtime()
        print(f"完成: {exe}")
        print(f"期望路径: {runtime_python_path()}")
        print(
            "说明: 题目「运行/评测」使用该固定环境；"
            "仍是本机本地执行，不是远程 OJ。"
        )
        return 0

    initial: Path | None = None
    root = project_root()
    if args.samples:
        initial = root / "samples"
    elif args.path:
        initial = Path(args.path)

    return run_app(initial)


if __name__ == "__main__":
    raise SystemExit(main())
