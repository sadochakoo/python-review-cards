from __future__ import annotations

import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .runtime_env import resolve_runtime_python

# Avoid console flash when parent is a windowed (.exe) process on Windows.
_CREATE_NO_WINDOW = 0x08000000 if sys.platform.startswith("win") else 0
if sys.platform.startswith("win"):
    _CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

# LIB 练习（numpy / pandas / matplotlib / Pillow / jieba 等）导入或演示常超过 OJ 的 2 秒。
LIB_RUN_TIMEOUT_SEC = 180.0

# 会弹出窗口、不能按超时杀掉的库
_WINDOW_IMPORT_RE = re.compile(
    r"(?m)^\s*(?:import\s+(?:turtle|tkinter|Tkinter|pygame|pyglet|wx|easygui|"
    r"matplotlib(?:\.pyplot)?|PIL(?:\.Image(?:Draw|Font|Filter|Enhance)?)?)"
    r"(?:\s+as\s+\w+)?"
    r"|from\s+(?:turtle|tkinter|Tkinter|pygame|pyglet|wx|easygui|"
    r"matplotlib(?:\.pyplot)?|PIL(?:\.Image(?:Draw|Font|Filter|Enhance)?)?)\s+import)"
)
_WINDOW_CALL_RE = re.compile(
    r"(?i)\b(?:plt\.show|pyplot\.show|Image\.show|\.show|imshow|"
    r"cv2\.imshow|mainloop|exitonclick|done)\s*\("
)
_WINDOW_TAGS = {
    "turtle",
    "tkinter",
    "pygame",
    "gui",
    "matplotlib",
    "mpl",
    "plot",
    "pillow",
    "pil",
    "image",
}
_TURTLE_IMPORT_RE = re.compile(
    r"(?m)^\s*(?:import\s+turtle(?:\s+as\s+\w+)?|from\s+turtle\s+import)"
)
_TURTLE_KEEPOPEN_RE = re.compile(
    r"\b(?:done|mainloop|exitonclick)\s*\("
)
_MATPLOTLIB_IMPORT_RE = re.compile(
    r"(?m)^\s*(?:import\s+matplotlib(?:\.pyplot)?(?:\s+as\s+\w+)?"
    r"|from\s+matplotlib(?:\.pyplot)?\s+import)"
)
_MATPLOTLIB_SHOW_RE = re.compile(
    r"(?i)\b(?:plt\.show|pyplot\.show|matplotlib\.pyplot\.show)\s*\("
)
_PIL_IMPORT_RE = re.compile(
    r"(?m)^\s*(?:import\s+PIL(?:\.Image(?:Draw|Font|Filter|Enhance)?)?(?:\s+as\s+\w+)?"
    r"|from\s+PIL(?:\.Image(?:Draw|Font|Filter|Enhance)?)?\s+import)"
)
# Only real (non-comment) Image.show / im.show — `# im.show()` must still autoshow.
_PIL_SHOW_RE = re.compile(
    r"(?im)^[^\n#]*\b(?:Image\.show|\bim\.show)\s*\("
)
# Bootstrap appended when courseware builds an Image but omits show().
_PIL_AUTOSHOW_SNIPPET = """
# 复习卡片：打开系统看图（课件常省略 Image.show）
try:
    from PIL import Image as _prc_Image
    _prc_imgs = [
        v for v in list(globals().values())
        if isinstance(v, _prc_Image.Image)
    ]
    if _prc_imgs:
        _prc_imgs[-1].show()
except Exception:
    pass
"""


# Minimal 1x1 red PNG (no Pillow needed in the frozen parent).
_DEMO_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf"
    b"\xc0\x00\x00\x00\x03\x00\x01\x00\x05\xfe\xd4\xef\x00\x00\x00\x00IEND"
    b"\xaeB`\x82"
)
# Minimal GIF89a 1x1 red (also no Pillow in parent).
_DEMO_GIF_BYTES = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\x00\x00\x00\x00\x00"
    b"!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
    b"\x00\x02\x02D\x01\x00;"
)


def _ensure_pil_sample_images(gui_dir: Path) -> None:
    """Drop tiny demo PNG/GIF into the GUI cwd for Image.open(\"demo.png\") snippets."""
    try:
        png = gui_dir / "demo.png"
        if not png.is_file():
            png.write_bytes(_DEMO_PNG_BYTES)
        gif = gui_dir / "demo.gif"
        if not gif.is_file():
            gif.write_bytes(_DEMO_GIF_BYTES)
    except OSError:
        pass
# Keep redirected log files open so the child process can write after we return.
_GUI_LOG_HANDLES: list = []

# Loaded in the *child* via PYTHONPATH sitecustomize (does not alter student
# line numbers). jieba resets its logger to DEBUG on import; a Filter on the
# named logger survives that and drops "Building prefix dict …" chatter while
# leaving student print()/tracebacks alone.
_SITECUSTOMIZE_JIEBA = """\
# PRC runner bootstrap — silence jieba dictionary-build logs for student runs.
import builtins
import logging
import sys


class _PrcJiebaQuietFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return False


def _prc_quiet_jieba() -> None:
    log = logging.getLogger("jieba")
    if not any(isinstance(f, _PrcJiebaQuietFilter) for f in log.filters):
        log.addFilter(_PrcJiebaQuietFilter())
    log.setLevel(logging.ERROR)
    root = sys.modules.get("jieba")
    if root is not None and hasattr(root, "setLogLevel"):
        try:
            root.setLogLevel(logging.ERROR)
        except Exception:
            pass


_prc_quiet_jieba()
_prc_orig_import = builtins.__import__


def _prc_import(name, globals=None, locals=None, fromlist=(), level=0):
    mod = _prc_orig_import(name, globals, locals, fromlist, level)
    if name == "jieba" or name.startswith("jieba."):
        _prc_quiet_jieba()
    return mod


builtins.__import__ = _prc_import
"""


@dataclass
class RunResult:
    ok: bool
    stdout: str
    stderr: str
    returncode: int
    timed_out: bool = False
    error: str = ""
    python_exe: str = ""


def looks_like_gui(code: str, tags: list[str] | None = None) -> bool:
    """True when 运行 should pop a window and must not be killed by OJ timeout."""
    text = code or ""
    if _WINDOW_IMPORT_RE.search(text) or _WINDOW_CALL_RE.search(text):
        return True
    if tags:
        lowered = {str(t).lower() for t in tags}
        if lowered & _WINDOW_TAGS:
            return True
    return False


def looks_like_turtle(code: str, tags: list[str] | None = None) -> bool:
    if _TURTLE_IMPORT_RE.search(code or ""):
        return True
    if tags and any(str(t).lower() == "turtle" for t in tags):
        return True
    return False


def looks_like_matplotlib(code: str, tags: list[str] | None = None) -> bool:
    if _MATPLOTLIB_IMPORT_RE.search(code or ""):
        return True
    if _MATPLOTLIB_SHOW_RE.search(code or ""):
        return True
    if tags and any(str(t).lower() in {"matplotlib", "mpl", "plot"} for t in tags):
        return True
    return False


def looks_like_pil(code: str, tags: list[str] | None = None) -> bool:
    """True when student code uses Pillow/PIL (Image / ImageDraw / …)."""
    text = code or ""
    if _PIL_IMPORT_RE.search(text):
        return True
    if re.search(r"(?i)\bImage\.show\s*\(", text):
        return True
    if tags and any(str(t).lower() in {"pillow", "pil", "image"} for t in tags):
        return True
    return False


def prepare_gui_code(code: str) -> str:
    """Keep turtle/matplotlib/PIL windows open so demos finish (courseware often omits done()/show())."""
    text = (code or "").rstrip() + "\n"
    if looks_like_matplotlib(text):
        # Force an interactive backend *before* student imports pyplot.
        # Agg / inherited MPLBACKEND=Agg makes plt.show() a no-op → "no figure".
        prefix = (
            "import os as _prc_mpl_os\n"
            "_prc_mpl_os.environ[\"MPLBACKEND\"] = \"TkAgg\"\n"
            "try:\n"
            "    import matplotlib as _prc_mpl\n"
            "    _prc_mpl.use(\"TkAgg\", force=True)\n"
            "except Exception:\n"
            "    pass\n\n"
        )
        text = prefix + text
        if not _MATPLOTLIB_SHOW_RE.search(text):
            text += (
                "\n# 复习卡片：显示图像窗口，看完后请手动关闭。\n"
                "try:\n"
                "    import matplotlib.pyplot as _prc_plt\n"
                "    if _prc_plt.get_fignums():\n"
                "        _prc_plt.show(block=True)\n"
                "except Exception:\n"
                "    pass\n"
            )
    if looks_like_pil(text):
        # Windows Image.show() uses os.startfile (async). Prefer real photo viewer.
        # If courseware never calls show(), open the last Image in globals.
        if not _PIL_SHOW_RE.search(text):
            text += _PIL_AUTOSHOW_SNIPPET
    if looks_like_turtle(text):
        prefix = (
            "try:\n"
            "    import turtle as _prc_t0\n"
            "    _prc_t0.TurtleScreen._RUNNING = True\n"
            "except Exception:\n"
            "    pass\n\n"
        )
        text = prefix + text
        if not _TURTLE_KEEPOPEN_RE.search(text):
            text += (
                "\n# 复习卡片：保持海龟窗口，看完后请手动关闭。\n"
                "import turtle as _prc_turtle\n"
                "_prc_turtle.done()\n"
            )
    return text


def _venv_home(python_exe: str) -> Path | None:
    cfg = Path(python_exe).resolve().parent.parent / "pyvenv.cfg"
    if not cfg.is_file():
        return None
    for line in cfg.read_text(encoding="utf-8").splitlines():
        if line.lower().startswith("home"):
            _, _, value = line.partition("=")
            home = Path(value.strip().strip('"'))
            if home.is_dir():
                return home
    return None


def _inject_tcl_tk_env(env: dict[str, str], python_exe: str) -> None:
    """Don't inherit the frozen app's Tcl paths; turtle needs the sidecar Python's Tcl/Tk."""
    for key in ("TCL_LIBRARY", "TK_LIBRARY", "TIX_LIBRARY", "TCLLIBPATH"):
        env.pop(key, None)
    home = _venv_home(python_exe)
    if home is None:
        return
    tcl = home / "tcl" / "tcl8.6"
    tk = home / "tcl" / "tk8.6"
    if tcl.is_dir():
        env["TCL_LIBRARY"] = str(tcl)
    if tk.is_dir():
        env["TK_LIBRARY"] = str(tk)


def _write_jieba_sitecustomize(site_dir: Path) -> None:
    site_dir.mkdir(parents=True, exist_ok=True)
    (site_dir / "sitecustomize.py").write_text(_SITECUSTOMIZE_JIEBA, encoding="utf-8")


def _child_env_with_jieba_silence(
    site_dir: Path, base: dict[str, str] | None = None
) -> dict[str, str]:
    """PYTHONPATH so the child loads our sitecustomize before user code."""
    env = dict(base) if base is not None else os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    existing = env.get("PYTHONPATH", "")
    prefix = str(site_dir)
    env["PYTHONPATH"] = prefix if not existing else prefix + os.pathsep + existing
    return env


def _resolve_exe(python_exe: str | None) -> tuple[str | None, RunResult | None]:
    if python_exe:
        return python_exe, None
    resolved = resolve_runtime_python()
    if resolved is None:
        return None, RunResult(
            ok=False,
            stdout="",
            stderr="",
            returncode=-1,
            error=(
                "运行环境未就绪：请先执行 scripts\\setup_runtime.bat "
                "或在应用内「帮助 → 选择 Python / 配置运行环境」"
            ),
        )
    return str(resolved), None


def start_python_gui(
    code: str,
    python_exe: str | None = None,
) -> RunResult:
    """Launch GUI demos in a separate process; do not kill them after 2s."""
    exe, fail = _resolve_exe(python_exe)
    if fail is not None:
        return fail
    assert exe is not None

    if not (code or "").strip():
        return RunResult(
            ok=False,
            stdout="",
            stderr="",
            returncode=-1,
            error="代码为空",
            python_exe=exe,
        )

    try:
        compile(code, "<user_code>", "exec")
    except SyntaxError as exc:
        detail = "".join(traceback.format_exception_only(exc))
        return RunResult(
            ok=False,
            stdout="",
            stderr=detail,
            returncode=1,
            error="语法错误，图形窗口不会启动。",
            python_exe=exe,
        )

    script_code = prepare_gui_code(code)
    gui_dir = Path(tempfile.gettempdir()) / "python-review-cards-gui"
    gui_dir.mkdir(parents=True, exist_ok=True)
    # Optional demo assets for Image.open("demo.png") style snippets.
    if looks_like_pil(code):
        _ensure_pil_sample_images(gui_dir)
    script = gui_dir / f"user_code_{os.getpid()}_{time.time_ns()}.py"
    script.write_text(script_code, encoding="utf-8")
    log_path = script.with_suffix(".log")
    site_dir = gui_dir / f"site_{os.getpid()}_{time.time_ns()}"
    _write_jieba_sitecustomize(site_dir)

    env = _child_env_with_jieba_silence(site_dir)
    env.setdefault("PYTHONUNBUFFERED", "1")
    # Interactive figure window (OJ/text runs use Agg instead).
    env["MPLBACKEND"] = "TkAgg"
    # Frozen parent may set Tcl paths that break sidecar turtle/Tk.
    _inject_tcl_tk_env(env, exe)

    log_handle = open(log_path, "w", encoding="utf-8")
    _GUI_LOG_HANDLES.append(log_handle)
    popen_kwargs: dict = {
        "args": [exe, str(script)],
        "cwd": str(gui_dir),
        "env": env,
        "stdout": log_handle,
        "stderr": subprocess.STDOUT,
        "close_fds": False,
    }
    if sys.platform.startswith("win"):
        # New console so a windowed (.exe) parent does not swallow the Tk window.
        # Do NOT use CREATE_NO_WINDOW / pythonw here — turtle/matplotlib/PIL often never appear.
        popen_kwargs["creationflags"] = (
            0x00000010  # CREATE_NEW_CONSOLE
            | 0x00000200  # CREATE_NEW_PROCESS_GROUP
            | 0x01000000  # CREATE_BREAKAWAY_FROM_JOB
        )
    try:
        proc = subprocess.Popen(**popen_kwargs)
    except OSError as exc:
        log_handle.close()
        return RunResult(
            ok=False,
            stdout="",
            stderr="",
            returncode=-1,
            error=str(exc),
            python_exe=exe,
        )

    # Syntax/import errors exit immediately — surface them instead of "window started".
    # Matplotlib import can exceed 0.6s; wait longer so Agg no-op exits are still caught.
    # Pillow Image.show() on Windows is async (os.startfile) and exits quickly with rc=0.
    try:
        quick_rc = proc.wait(timeout=2.5)
    except subprocess.TimeoutExpired:
        quick_rc = None
    log_handle.flush()
    log_text = ""
    try:
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        log_text = ""
    if quick_rc is not None:
        # PIL: startfile returns immediately after launching the system viewer.
        if looks_like_pil(code) and quick_rc == 0:
            return RunResult(
                ok=True,
                stdout=(
                    "已用系统看图程序打开图片（Pillow Image.show，独立进程）。\n"
                    "请查看弹出的图片窗口；看完后关闭即可。"
                ),
                stderr=log_text,
                returncode=0,
                python_exe=exe,
            )
        return RunResult(
            ok=False,
            stdout="",
            stderr=log_text,
            returncode=quick_rc,
            error="图形程序立刻退出，窗口不会保持。请看下方报错。",
            python_exe=exe,
        )

    if looks_like_matplotlib(code):
        kind = "matplotlib 图像"
    elif looks_like_pil(code):
        kind = "PIL 图片"
    else:
        kind = "海龟/图形"
    return RunResult(
        ok=True,
        stdout=(
            f"已启动{kind}窗口（独立进程，不使用 2 秒超时）。\n"
            "请查看新弹出的窗口；看完后关闭该窗口即可结束。"
        ),
        stderr=log_text,
        returncode=0,
        python_exe=exe,
    )


def _prepare_stdin(stdin_data: str) -> str:
    """Ensure input() can finish a line (EOF alone is fragile across hosts)."""
    if stdin_data is None:
        return ""
    if stdin_data == "":
        return ""
    if stdin_data.endswith("\n"):
        return stdin_data
    return stdin_data + "\n"


def run_python(
    code: str,
    stdin_data: str = "",
    timeout: float = 2.0,
    python_exe: str | None = None,
    on_output: Callable[[str, str], None] | None = None,
) -> RunResult:
    """Run user code in the app sidecar runtime (or an explicit interpreter).

    Uses a subprocess (never in-process exec). Call from a worker thread so the
    Qt UI stays responsive during long sleeps. Optional ``on_output(text, stream)``
    receives streamed chunks (``stream`` is ``\"stdout\"`` or ``\"stderr\"``);
    invoke it from the caller thread via an internal queue pump.

    Non-GUI path (OJ 评测 / text「运行」): forces MPLBACKEND=Agg so matplotlib
    never tries to open a window under CREATE_NO_WINDOW.
    """
    exe, fail = _resolve_exe(python_exe)
    if fail is not None:
        return fail
    assert exe is not None

    if not code.strip():
        return RunResult(
            ok=False,
            stdout="",
            stderr="",
            returncode=-1,
            error="代码为空",
            python_exe=exe,
        )

    with tempfile.TemporaryDirectory(prefix="prc_") as tmp:
        tmp_path = Path(tmp)
        _write_jieba_sitecustomize(tmp_path)
        script = tmp_path / "user_code.py"
        script.write_text(code, encoding="utf-8")
        env = _child_env_with_jieba_silence(tmp_path)
        # Unbuffered so print() before time.sleep() can stream to the UI.
        env.setdefault("PYTHONUNBUFFERED", "1")
        # Headless for OJ / text runs — interactive figures use start_python_gui.
        env["MPLBACKEND"] = "Agg"
        try:
            proc = subprocess.Popen(
                [exe, "-u", str(script)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=tmp,
                env=env,
                creationflags=_CREATE_NO_WINDOW,
            )
        except OSError as exc:
            return RunResult(
                ok=False,
                stdout="",
                stderr="",
                returncode=-1,
                error=str(exc),
                python_exe=exe,
            )

        out_chunks: list[str] = []
        err_chunks: list[str] = []
        chunk_q: queue.Queue[tuple[str, str] | None] = queue.Queue()

        def _reader(stream, sink: list[str], label: str) -> None:
            try:
                assert stream is not None
                # readline() returns promptly on newline (unlike read(n) which may
                # wait for n bytes) so print()+sleep streams to the UI.
                while True:
                    piece = stream.readline()
                    if not piece:
                        break
                    sink.append(piece)
                    chunk_q.put((piece, label))
            except OSError:
                pass
            finally:
                chunk_q.put(None)

        t_out = threading.Thread(
            target=_reader, args=(proc.stdout, out_chunks, "stdout"), daemon=True
        )
        t_err = threading.Thread(
            target=_reader, args=(proc.stderr, err_chunks, "stderr"), daemon=True
        )
        t_out.start()
        t_err.start()

        payload = _prepare_stdin(stdin_data)
        try:
            assert proc.stdin is not None
            if payload:
                proc.stdin.write(payload)
            proc.stdin.close()
        except OSError:
            pass

        deadline = time.monotonic() + max(0.0, float(timeout))
        timed_out = False
        readers_done = 0
        while True:
            # Pump stream chunks on this (worker) thread so on_output is safe.
            try:
                while True:
                    item = chunk_q.get_nowait()
                    if item is None:
                        readers_done += 1
                    elif on_output is not None:
                        text, label = item
                        on_output(text, label)
            except queue.Empty:
                pass

            if proc.poll() is not None and readers_done >= 2:
                break

            if time.monotonic() >= deadline:
                timed_out = True
                break

            # Short sleep keeps CPU calm without freezing a worker-thread caller.
            try:
                item = chunk_q.get(timeout=0.05)
            except queue.Empty:
                continue
            if item is None:
                readers_done += 1
            elif on_output is not None:
                text, label = item
                on_output(text, label)

        if timed_out:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.0)
            except Exception:
                pass
            # Drain remaining reader output briefly.
            drain_deadline = time.monotonic() + 0.5
            while readers_done < 2 and time.monotonic() < drain_deadline:
                try:
                    item = chunk_q.get(timeout=0.05)
                except queue.Empty:
                    continue
                if item is None:
                    readers_done += 1
                elif on_output is not None:
                    text, label = item
                    on_output(text, label)
            t_out.join(timeout=0.2)
            t_err.join(timeout=0.2)
            return RunResult(
                ok=False,
                stdout="".join(out_chunks),
                stderr="".join(err_chunks),
                returncode=-1,
                timed_out=True,
                error=f"超时（>{timeout}s）",
                python_exe=exe,
            )

        t_out.join(timeout=1.0)
        t_err.join(timeout=1.0)
        # Final drain
        while readers_done < 2:
            try:
                item = chunk_q.get(timeout=0.2)
            except queue.Empty:
                break
            if item is None:
                readers_done += 1
            elif on_output is not None:
                text, label = item
                on_output(text, label)

        rc = proc.returncode if proc.returncode is not None else -1
        return RunResult(
            ok=rc == 0,
            stdout="".join(out_chunks),
            stderr="".join(err_chunks),
            returncode=rc,
            python_exe=exe,
        )
