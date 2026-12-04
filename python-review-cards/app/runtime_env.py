from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# Optional override for tests / advanced users
ENV_PYTHON_VAR = "PRC_RUNTIME_PYTHON"

# Persisted next to the app so portable zips keep the choice when possible
_PREFERENCE_FILE = "python-choice.json"


@dataclass(frozen=True)
class DetectedPython:
    """A real CPython that can bootstrap runtime/venv."""

    path: Path
    version: str  # e.g. "3.11"
    version_full: str  # e.g. "3.11.15"
    source: str  # py-launcher | path | custom | preference

    @property
    def label(self) -> str:
        return f"Python {self.version_full}  —  {self.path}"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def project_root() -> Path:
    """
    App root directory.

    - Dev: python-review-cards/
    - Packaged (PyInstaller onedir): folder containing the .exe
      (runtime/ and samples/ live next to the exe)
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def runtime_dir() -> Path:
    return project_root() / "runtime"


def preference_path() -> Path:
    return runtime_dir() / _PREFERENCE_FILE


def load_python_preference() -> dict:
    path = preference_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_python_preference(
    *,
    bootstrap_python: str | Path,
    version: str = "",
    version_full: str = "",
) -> None:
    runtime_dir().mkdir(parents=True, exist_ok=True)
    payload = {
        "bootstrap_python": str(Path(bootstrap_python)),
        "version": version,
        "version_full": version_full,
    }
    preference_path().write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _version_tag(version: str) -> str:
    """Normalize '3.11' / '3.11.15' → '3.11' for folder names."""
    m = re.match(r"^(\d+)\.(\d+)", (version or "").strip())
    if not m:
        return "default"
    return f"{m.group(1)}.{m.group(2)}"


def runtime_venv_dir(version: str | None = None) -> Path:
    """
    Sidecar venv directory.

    Prefer versioned folders (runtime/venv-3.11) so users can switch
    interpreters without always wiping. Legacy runtime/venv is used when
    no preference / version is known.
    """
    pref = load_python_preference()
    ver = version or pref.get("version") or ""
    tag = _version_tag(str(ver)) if ver else ""
    if tag and tag != "default":
        return runtime_dir() / f"venv-{tag}"
    # Prefer legacy path if it already exists; else versioned default folder
    legacy = runtime_dir() / "venv"
    if legacy.is_dir() and not ver:
        return legacy
    if tag and tag != "default":
        return runtime_dir() / f"venv-{tag}"
    return legacy


def runtime_requirements_path() -> Path:
    return runtime_dir() / "requirements-runtime.txt"


def runtime_python_path(version: str | None = None) -> Path:
    """Expected interpreter path inside the sidecar venv (OS-specific)."""
    venv = runtime_venv_dir(version)
    if sys.platform.startswith("win"):
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def probe_python(exe: str | Path, *, timeout: float = 12.0) -> DetectedPython | None:
    """Return DetectedPython if ``exe`` is a usable CPython file."""
    path = Path(exe)
    try:
        if not path.is_file():
            return None
    except OSError:
        return None

    # Reject the frozen GUI itself
    try:
        if is_frozen() and path.resolve() == Path(sys.executable).resolve():
            return None
    except OSError:
        pass

    # Reject Windows Store python stubs (tiny / zero product version)
    try:
        if path.stat().st_size < 50_000 and "WindowsApps" in str(path):
            return None
    except OSError:
        return None

    try:
        proc = subprocess.run(
            [
                str(path),
                "-c",
                "import sys; v=sys.version_info; "
                "print(f'{v[0]}.{v[1]}'); "
                "print(f'{v[0]}.{v[1]}.{v[2]}')",
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    if proc.returncode != 0:
        return None
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    if len(lines) < 2:
        return None
    version, version_full = lines[0], lines[1]
    if not re.match(r"^\d+\.\d+$", version):
        return None
    return DetectedPython(
        path=path.resolve(),
        version=version,
        version_full=version_full,
        source="probe",
    )


def _parse_py_launcher_list(text: str) -> list[tuple[str, str]]:
    """
    Parse ``py -0p`` output.

    Example lines:
      -V:3.14 *        D:\\Python\\Python314\\python.exe
      -V:Astral/CPython3.11.15 C:\\Users\\...\\python.exe
    """
    results: list[tuple[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("Installed"):
            continue
        # Drop leading -V: tag, optional *, then path
        m = re.match(
            r"^-V:(\S+)\s+\*?\s*(.+)$",
            line,
        )
        if not m:
            # Sometimes: 3.11-64    C:\...\python.exe
            m2 = re.match(r"^(\S+)\s+(\S.+)$", line)
            if not m2:
                continue
            tag, path = m2.group(1), m2.group(2).strip()
        else:
            tag, path = m.group(1), m.group(2).strip()
        path = path.strip().strip('"')
        if path.lower().endswith("python.exe") or path.lower().endswith("python"):
            results.append((tag, path))
    return results


def discover_installed_pythons() -> list[DetectedPython]:
    """Find installed CPythons (deduped by resolved path)."""
    found: dict[str, DetectedPython] = {}

    def _add(dp: DetectedPython | None, source: str) -> None:
        if dp is None:
            return
        key = str(dp.path).lower()
        if key in found:
            return
        found[key] = DetectedPython(
            path=dp.path,
            version=dp.version,
            version_full=dp.version_full,
            source=source,
        )

    # 1) Windows py launcher inventory
    if sys.platform.startswith("win"):
        py = shutil.which("py")
        if py:
            try:
                proc = subprocess.run(
                    [py, "-0p"],
                    capture_output=True,
                    text=True,
                    timeout=20,
                    check=False,
                )
                listing = proc.stdout or proc.stderr or ""
                for _tag, path in _parse_py_launcher_list(listing):
                    _add(probe_python(path), "py-launcher")
            except (OSError, subprocess.SubprocessError):
                pass

        # Common named versions via py -3.X
        for minor in (10, 11, 12, 13, 14):
            try:
                proc = subprocess.run(
                    ["py", f"-3.{minor}", "-c", "import sys; print(sys.executable)"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                if proc.returncode == 0:
                    exe = proc.stdout.strip().splitlines()[-1].strip()
                    _add(probe_python(exe), "py-launcher")
            except (OSError, subprocess.SubprocessError):
                continue

    # 2) PATH python / python3
    for name in ("python", "python3"):
        which = shutil.which(name)
        if which:
            _add(probe_python(which), "path")

    # 3) Dev: current interpreter (not frozen)
    if not is_frozen():
        _add(probe_python(sys.executable), "current")

    # 4) Saved preference path (even if not on PATH)
    pref = load_python_preference().get("bootstrap_python", "")
    if pref:
        _add(probe_python(pref), "preference")

    # Sort: newer major.minor first, then by path
    def _sort_key(d: DetectedPython) -> tuple:
        parts = d.version.split(".")
        maj = int(parts[0]) if parts else 0
        minor = int(parts[1]) if len(parts) > 1 else 0
        return (-maj, -minor, str(d.path).lower())

    return sorted(found.values(), key=_sort_key)


def find_bootstrap_python(
    preferred: str | Path | None = None,
    *,
    version: str | None = None,
) -> str | None:
    """
    A real CPython usable to *create* runtime/venv.

    When frozen, ``sys.executable`` is the GUI .exe and cannot create a venv.
    """
    # Explicit preferred path first
    if preferred:
        dp = probe_python(preferred)
        if dp is None:
            return None
        if version and _version_tag(dp.version) != _version_tag(version):
            return None
        return str(dp.path)

    # Saved preference
    pref = load_python_preference()
    pref_path = pref.get("bootstrap_python", "")
    if pref_path:
        dp = probe_python(pref_path)
        if dp is not None:
            if not version or _version_tag(dp.version) == _version_tag(version):
                return str(dp.path)

    installed = discover_installed_pythons()
    if version:
        want = _version_tag(version)
        for dp in installed:
            if _version_tag(dp.version) == want:
                return str(dp.path)
        return None

    if installed:
        return str(installed[0].path)

    # Last-resort legacy probes (may hit Store stub — probe filters it)
    if not is_frozen():
        dp = probe_python(sys.executable)
        if dp:
            return str(dp.path)

    candidates: list[list[str]] = []
    if sys.platform.startswith("win"):
        candidates.append(["py", "-3"])
        candidates.append(["python"])
        candidates.append(["python3"])
    else:
        candidates.append(["python3"])
        candidates.append(["python"])

    for cmd in candidates:
        exe = shutil.which(cmd[0])
        if not exe:
            continue
        try:
            proc = subprocess.run(
                [exe, *cmd[1:], "-c", "import sys; print(sys.executable)"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if proc.returncode == 0:
                path = proc.stdout.strip().splitlines()[-1].strip()
                dp = probe_python(path)
                if dp:
                    return str(dp.path)
        except (OSError, subprocess.SubprocessError):
            continue
    return None


def resolve_runtime_python() -> Path | None:
    """Return usable sidecar (or override) Python, or None if missing."""
    override = os.environ.get(ENV_PYTHON_VAR, "").strip()
    if override:
        path = Path(override)
        return path if path.is_file() else None
    path = runtime_python_path()
    return path if path.is_file() else None


def runtime_status_text() -> str:
    exe = resolve_runtime_python()
    pref = load_python_preference()
    ver = pref.get("version_full") or pref.get("version") or ""
    if exe is None:
        hint = f"（已选 Python {ver}）" if ver else ""
        if is_frozen():
            return f"运行环境未就绪{hint} — 帮助 → 选择 Python / 配置运行环境"
        return (
            f"运行环境未就绪{hint} — 请 scripts\\setup_runtime.bat "
            "或 帮助 → 选择 Python / 配置运行环境"
        )
    try:
        rel = exe.relative_to(project_root())
        where = str(rel)
    except ValueError:
        where = str(exe)
    ver_bit = f" · Python {ver}" if ver else ""
    return f"运行环境：{where}{ver_bit}（本地固定 venv）"


def missing_runtime_message() -> str:
    root = project_root()
    pref = load_python_preference()
    ver = pref.get("version") or ""
    venv = runtime_venv_dir()
    ver_line = f"\n已选版本：Python {ver}\n" if ver else "\n"
    return (
        "尚未配置题目运行环境。\n"
        f"{ver_line}\n"
        "OJ / 库练习都在应用旁的固定 Python 环境中执行，"
        "不依赖系统里碰巧装了哪些包。\n\n"
        "请使用菜单：帮助 → 选择 Python 版本…\n"
        "或：帮助 → 配置 / 刷新运行环境\n"
        "（开发模式也可：scripts\\setup_runtime.bat）\n\n"
        f"期望位置：\n  {venv}\n\n"
        f"应用目录：\n  {root}\n\n"
        "说明：仍是本机本地执行，不是远程 OJ；隔离 = 固定应用环境。"
    )


def _venv_python_version(exe: Path) -> str | None:
    dp = probe_python(exe)
    return dp.version if dp else None


def setup_runtime(
    *,
    python_bootstrap: str | None = None,
    preferred_version: str | None = None,
    upgrade_pip: bool = True,
    recreate: bool = False,
) -> Path:
    """
    Create/refresh a versioned runtime/venv and install requirements-runtime.txt.

    ``python_bootstrap`` is only used to create the venv; user code runs
    inside that venv afterwards.
    """
    req = runtime_requirements_path()
    if not req.is_file():
        raise FileNotFoundError(
            f"缺少依赖清单: {req}\n"
            "打包版请确认 exe 同目录下存在 runtime\\requirements-runtime.txt"
        )

    runtime_dir().mkdir(parents=True, exist_ok=True)

    # Resolve bootstrap interpreter
    bootstrap = python_bootstrap
    if not bootstrap:
        bootstrap = find_bootstrap_python(version=preferred_version)

    if not bootstrap:
        ver = preferred_version or load_python_preference().get("version") or ""
        if ver:
            raise RuntimeError(
                f"未找到可用的 Python {ver}。\n\n"
                f"本机似乎没有安装该版本，或「py -{ver}」无法启动。\n"
                "请先从 python.org 安装对应版本（勾选 Add to PATH），\n"
                "或在「帮助 → 选择 Python 版本」中改选已安装的解释器 / 浏览 python.exe。"
            )
        raise RuntimeError(
            "找不到可用的系统 Python 来创建运行环境。\n\n"
            "请安装 Python 3.10+（勾选 Add to PATH），\n"
            "或在「帮助 → 选择 Python 版本」中浏览到 python.exe，\n"
            "或重新用 scripts\\build_windows.bat 打包（构建时会预置 runtime）。"
        )

    probed = probe_python(bootstrap)
    if probed is None:
        raise RuntimeError(
            f"所选解释器不可用：\n  {bootstrap}\n\n"
            "请确认该 python.exe 能独立运行（不是 Microsoft Store 占位程序）。\n"
            "可在「帮助 → 选择 Python 版本」中重新选择或浏览。"
        )

    if preferred_version and _version_tag(probed.version) != _version_tag(
        preferred_version
    ):
        raise RuntimeError(
            f"所选解释器是 Python {probed.version_full}，"
            f"与要求的 {preferred_version} 不一致。\n"
            "请重新选择匹配的版本。"
        )

    # Persist choice before creating venv
    save_python_preference(
        bootstrap_python=probed.path,
        version=probed.version,
        version_full=probed.version_full,
    )

    target = runtime_venv_dir(probed.version)
    exe_path = runtime_python_path(probed.version)

    need_create = recreate or not exe_path.is_file()
    if exe_path.is_file() and not recreate:
        existing_ver = _venv_python_version(exe_path)
        if existing_ver and _version_tag(existing_ver) != _version_tag(probed.version):
            need_create = True

    if need_create:
        if target.exists():
            shutil.rmtree(target, ignore_errors=False)
        try:
            subprocess.run(
                [str(probed.path), "-m", "venv", str(target)],
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or str(exc)).strip()
            raise RuntimeError(
                f"无法用 Python {probed.version_full} 创建虚拟环境。\n"
                f"解释器：{probed.path}\n\n"
                f"详情：{detail or 'venv 创建失败'}"
            ) from exc

    exe = runtime_python_path(probed.version)
    if not exe.is_file():
        raise RuntimeError(f"创建 venv 失败，未找到: {exe}")

    if upgrade_pip:
        try:
            subprocess.run(
                [str(exe), "-m", "pip", "install", "--upgrade", "pip"],
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or str(exc)).strip()
            raise RuntimeError(f"升级 pip 失败：\n{detail}") from exc

    try:
        subprocess.run(
            [str(exe), "-m", "pip", "install", "-r", str(req)],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise RuntimeError(
            f"安装课程库失败（Python {probed.version_full}）：\n{detail}"
        ) from exc

    return exe


def curated_packages_summary() -> str:
    req = runtime_requirements_path()
    if not req.is_file():
        return "(无清单)"
    lines: list[str] = []
    for raw in req.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        lines.append(line)
    return ", ".join(lines) if lines else "(空)"


# Snapshots for simple imports (prefer the functions above in new code)
PROJECT_ROOT = project_root()
RUNTIME_DIR = runtime_dir()
RUNTIME_VENV = runtime_venv_dir()
RUNTIME_REQUIREMENTS = runtime_requirements_path()
