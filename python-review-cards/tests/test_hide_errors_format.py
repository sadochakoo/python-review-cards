"""Display-only hide-errors filtering for OJ / run output."""

from __future__ import annotations

from app.judge import CaseResult, JudgeReport, format_judge_report
from app.models import TestCase
from app.runner import RunResult


def _case(
    *,
    passed: bool,
    message: str,
    stderr: str = "",
    expected: str = "",
    actual: str = "",
    timed_out: bool = False,
    error: str = "",
) -> CaseResult:
    return CaseResult(
        case=TestCase(index=1, name="1", stdin="", stdout=expected),
        passed=passed,
        run=RunResult(
            ok=passed,
            stdout=actual,
            stderr=stderr,
            returncode=0 if passed else 1,
            timed_out=timed_out,
            error=error,
        ),
        expected=expected,
        actual=actual,
        message=message,
    )


def test_format_judge_marks_only_no_reason() -> None:
    report = JudgeReport(
        passed_count=0,
        total=1,
        cases=[
            _case(
                passed=False,
                message="运行出错",
                stderr="Traceback (most recent call last):\n  ValueError: boom\n",
            )
        ],
    )
    shown = format_judge_report(report, hide_errors=False)
    hidden = format_judge_report(report, hide_errors=True)
    assert "— 运行出错" in shown
    assert "Traceback" in shown
    assert "结果：0/1 通过" in hidden
    assert "✗ 测试点 1" in hidden
    assert "运行出错" not in hidden
    assert "运行失败" not in hidden
    assert "Traceback" not in hidden
    assert "—" not in hidden.split("\n", 1)[-1]  # no reason dash on case line


def test_format_judge_hides_mismatch_keeps_mark() -> None:
    report = JudgeReport(
        passed_count=0,
        total=1,
        cases=[
            _case(
                passed=False,
                message="输出不匹配",
                expected="want-this",
                actual="got-that",
            )
        ],
    )
    full = format_judge_report(report, hide_errors=False)
    hidden = format_judge_report(report, hide_errors=True)
    assert "输出不匹配" in full and "want-this" in full
    assert "结果：0/1 通过" in hidden
    assert "✗ 测试点 1" in hidden
    assert "输出不匹配" not in hidden
    assert "want-this" not in hidden
    assert "got-that" not in hidden


def test_format_judge_pass_mark_only_when_hiding() -> None:
    report = JudgeReport(
        passed_count=1,
        total=1,
        cases=[_case(passed=True, message="通过", expected="1", actual="1")],
    )
    hidden = format_judge_report(report, hide_errors=True)
    assert "结果：1/1 通过" in hidden
    assert "✓ 测试点 1" in hidden
    assert "— 通过" not in hidden
