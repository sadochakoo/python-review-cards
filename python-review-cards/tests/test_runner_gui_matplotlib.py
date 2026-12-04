"""GUI detection + matplotlib/jieba runner helpers."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.runner import (
    looks_like_gui,
    looks_like_matplotlib,
    prepare_gui_code,
    run_python,
    start_python_gui,
)

_SIDECAR_CANDIDATES = [
    Path(r"C:\Users\31208\Desktop\Python程序设计-考试复习资料\软件\PythonReviewCards-md\runtime\venv\Scripts\python.exe"),
    Path(r"C:\Users\31208\Desktop\Python程序设计-考试复习资料\软件\PythonReviewCards\runtime\venv\Scripts\python.exe"),
    Path(__file__).resolve().parents[1] / "dist" / "PythonReviewCards" / "runtime" / "venv" / "Scripts" / "python.exe",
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


def test_looks_like_matplotlib_import_and_show() -> None:
    code = "import matplotlib.pyplot as plt\nplt.plot([1, 2, 3])\nplt.show()\n"
    assert looks_like_matplotlib(code)
    assert looks_like_gui(code)


def test_looks_like_matplotlib_import_without_show() -> None:
    code = "import matplotlib.pyplot as plt\nplt.plot([1, 2, 3])\n"
    assert looks_like_matplotlib(code)
    assert looks_like_gui(code)


def test_looks_like_matplotlib_tag() -> None:
    assert looks_like_gui("print(1)", tags=["matplotlib"])
    assert looks_like_matplotlib("print(1)", tags=["mpl"])


def test_prepare_gui_code_forces_tkagg_and_show() -> None:
    code = "import matplotlib.pyplot as plt\nplt.plot([1, 2, 3])\n"
    out = prepare_gui_code(code)
    assert 'MPLBACKEND"] = "TkAgg"' in out or "MPLBACKEND\"] = \"TkAgg\"" in out
    assert 'use("TkAgg"' in out or "use('TkAgg'" in out
    assert "show(block=True)" in out
    assert "plt.plot([1, 2, 3])" in out


def test_prepare_gui_code_keeps_existing_show() -> None:
    code = "import matplotlib.pyplot as plt\nplt.plot([1])\nplt.show()\n"
    out = prepare_gui_code(code)
    assert out.count("show(block=True)") == 0
    assert "plt.show()" in out
    assert "TkAgg" in out


def test_run_python_sets_agg_and_silences_jieba(python_exe: str) -> None:
    """OJ/text path: Agg backend + no jieba Building noise (if jieba installed)."""
    code = (
        "import os\n"
        "print(os.environ.get('MPLBACKEND', ''))\n"
        "try:\n"
        "    import jieba\n"
        "    print('jieba-ok')\n"
        "except ImportError:\n"
        "    print('jieba-missing')\n"
    )
    result = run_python(code, timeout=30.0, python_exe=python_exe)
    assert result.ok, result.stderr or result.error
    assert "Agg" in result.stdout
    assert "Building prefix dict" not in result.stderr
    assert "Loading model" not in result.stderr


@pytest.mark.skipif(os.environ.get("PRC_SKIP_GUI_SMOKE") == "1", reason="GUI smoke skipped")
def test_start_python_gui_matplotlib_stays_alive(python_exe: str) -> None:
    """Interactive path: process must not exit immediately (TkAgg + show blocks)."""
    code = (
        "import matplotlib.pyplot as plt\n"
        "plt.plot([1, 2, 3])\n"
        "plt.show()\n"
    )
    result = start_python_gui(code, python_exe=python_exe)
    assert result.ok, (result.error, result.stderr)
    assert "窗口" in result.stdout
