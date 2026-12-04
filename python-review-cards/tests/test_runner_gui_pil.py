"""GUI detection + Pillow/PIL runner helpers."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.runner import (
    looks_like_gui,
    looks_like_pil,
    prepare_gui_code,
    run_python,
    start_python_gui,
)

_SIDECAR_CANDIDATES = [
    Path(
        r"C:\Users\31208\Desktop\Python程序设计-考试复习资料\软件\PythonReviewCards-md"
        r"\runtime\venv\Scripts\python.exe"
    ),
    Path(
        r"C:\Users\31208\Desktop\Python程序设计-考试复习资料\软件\PythonReviewCards"
        r"\runtime\venv\Scripts\python.exe"
    ),
    Path(__file__).resolve().parents[1]
    / "dist"
    / "PythonReviewCards"
    / "runtime"
    / "venv"
    / "Scripts"
    / "python.exe",
]


def _sidecar_python() -> str | None:
    for p in _SIDECAR_CANDIDATES:
        if p.is_file():
            return str(p)
    return None


@pytest.fixture
def python_exe() -> str:
    exe = _sidecar_python()
    if not exe:
        pytest.skip("sidecar runtime python not found")
    return exe


def test_looks_like_pil_from_import() -> None:
    code = "from PIL import Image\nim = Image.new('RGB', (10, 10), 'red')\n"
    assert looks_like_pil(code)
    assert looks_like_gui(code)


def test_looks_like_pil_image_draw() -> None:
    code = (
        "from PIL import Image, ImageDraw\n"
        "im = Image.new('RGB', (20, 10), 'white')\n"
        "ImageDraw.Draw(im).line((0, 0, 19, 9), fill='red')\n"
    )
    assert looks_like_pil(code)
    assert looks_like_gui(code)


def test_looks_like_pil_tag() -> None:
    assert looks_like_gui("print(1)", tags=["pillow"])
    assert looks_like_pil("print(1)", tags=["pil"])
    assert looks_like_pil("print(1)", tags=["image"])


def test_prepare_gui_code_autoshow_when_omitted() -> None:
    code = "from PIL import Image\nim = Image.new('RGB', (200, 100), (255, 0, 0))\n"
    out = prepare_gui_code(code)
    assert "_prc_imgs[-1].show()" in out
    assert "Image.new" in out


def test_prepare_gui_code_skips_autoshow_when_show_present() -> None:
    code = (
        "from PIL import Image\n"
        "im = Image.new('RGB', (200, 100), (255, 0, 0))\n"
        "im.show()\n"
    )
    out = prepare_gui_code(code)
    assert out.count("_prc_imgs[-1].show()") == 0
    assert "im.show()" in out


def test_prepare_gui_code_autoshow_when_show_commented() -> None:
    """Courseware often leaves `# im.show()` — still need a viewer."""
    code = (
        "from PIL import Image\n"
        "im = Image.new('RGB', (100, 60), (255, 0, 0))\n"
        "im.save('_tmp_pil.png')\n"
        "# im.show()\n"
        "print(im.mode, im.size)\n"
    )
    out = prepare_gui_code(code)
    assert "_prc_imgs[-1].show()" in out


def test_run_python_pil_stays_headless_for_oj(python_exe: str) -> None:
    """OJ/text path must not open a viewer (CREATE_NO_WINDOW + no autoshow)."""
    code = (
        "from PIL import Image\n"
        "im = Image.new('RGB', (8, 4), 'blue')\n"
        "print(im.mode, im.size)\n"
    )
    result = run_python(code, timeout=30.0, python_exe=python_exe)
    assert result.ok, result.stderr or result.error
    assert "RGB" in result.stdout
    assert "(8, 4)" in result.stdout


@pytest.mark.skipif(os.environ.get("PRC_SKIP_GUI_SMOKE") == "1", reason="GUI smoke skipped")
def test_start_python_gui_pil_show_ok(python_exe: str) -> None:
    """Smoke: Image.show() via GUI path reports success (system viewer)."""
    code = (
        "from PIL import Image\n"
        "Image.new('RGB', (200, 100), (255, 0, 0)).show()\n"
    )
    result = start_python_gui(code, python_exe=python_exe)
    assert result.ok, (result.error, result.stderr)
    assert "图片" in result.stdout or "看图" in result.stdout
