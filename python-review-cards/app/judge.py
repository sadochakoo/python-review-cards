from __future__ import annotations

from dataclasses import dataclass

from .models import Card, TestCase
from .runner import RunResult, run_python


@dataclass
class CaseResult:
    case: TestCase
    passed: bool
    run: RunResult
    expected: str
    actual: str
    message: str = ""


@dataclass
class JudgeReport:
    passed_count: int
    total: int
    cases: list[CaseResult]

    @property
    def all_passed(self) -> bool:
        return self.total > 0 and self.passed_count == self.total


def _normalize_output(text: str) -> str:
    """Normalize trailing whitespace per line; keep internal spacing."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    # Drop a single trailing empty line (common print() artifact)
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(line.rstrip() for line in lines)


def judge_card(card: Card, code: str, python_exe: str | None = None) -> JudgeReport:
    results: list[CaseResult] = []
    for case in card.tests:
        run = run_python(
            code,
            stdin_data=case.stdin,
            timeout=card.timeout_sec,
            python_exe=python_exe,
        )
        expected = _normalize_output(case.stdout or "")
        actual = _normalize_output(run.stdout or "")
        stderr = run.stderr or ""
        if run.timed_out:
            passed = False
            message = run.error or "超时"
        elif run.error and not run.stdout and not stderr:
            passed = False
            message = run.error
        elif run.returncode != 0:
            passed = False
            # Common when code calls input() but got no/empty stdin
            if "EOFError" in stderr:
                message = "运行出错（读输入失败 EOF）"
            else:
                message = "运行出错"
        elif actual == expected:
            passed = True
            message = "通过"
        else:
            passed = False
            message = "输出不匹配"
        results.append(
            CaseResult(
                case=case,
                passed=passed,
                run=run,
                expected=expected,
                actual=actual,
                message=message,
            )
        )

    passed_count = sum(1 for r in results if r.passed)
    return JudgeReport(passed_count=passed_count, total=len(results), cases=results)


def format_judge_report(
    report: JudgeReport, *, hide_errors: bool = False
) -> str:
    """Format OJ results for the output pane.

    When ``hide_errors`` is True: keep score + ✓/✗ marks only —
    no case reason text (运行出错/输出不匹配/…), no stderr, no 期望/实际.
    Judging itself is unchanged — only the displayed text is filtered.
    """
    if report.total == 0:
        return "没有测试点。"

    lines = [f"结果：{report.passed_count}/{report.total} 通过", ""]
    for cr in report.cases:
        mark = "✓" if cr.passed else "✗"
        label = cr.case.name or str(cr.case.index)
        if hide_errors:
            lines.append(f"{mark} 测试点 {label}")
        else:
            lines.append(f"{mark} 测试点 {label} — {cr.message}")
        if not cr.passed and not hide_errors:
            stderr = cr.run.stderr or ""
            if stderr.strip():
                lines.append("--- stderr ---")
                lines.append(stderr.rstrip())
            if cr.message == "输出不匹配":
                lines.append("--- 期望 ---")
                lines.append(cr.expected if cr.expected else "(空)")
                lines.append("--- 实际 ---")
                lines.append(cr.actual if cr.actual else "(空)")
            elif "EOF" in cr.message:
                lines.append(
                    "提示：本题需要从标准输入读数据。"
                    "请点「评测」（会自动喂测试点输入）；"
                    "「运行」已改为使用测试点 1 的输入做试跑。"
                )
            elif cr.run.timed_out:
                lines.append(cr.run.error)
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"
