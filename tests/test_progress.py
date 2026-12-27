from __future__ import annotations

import io

from shopstack.progress import ProgressReporter


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_progress_reporter_renders_interactive_bar() -> None:
    stream = _Terminal()
    reporter = ProgressReporter(stream=stream)

    reporter(25, "retrieve archive")
    reporter(25, "retrieve archive")
    reporter(50, "build image")
    reporter.finish()

    output = stream.getvalue()
    assert "\r[" in output
    assert " 25% retrieve archive" in output
    assert " 50% build image" in output
    assert output.endswith("\n")
    assert output.rstrip().endswith("build image")


def test_progress_reporter_writes_plain_lines_when_not_interactive() -> None:
    stream = io.StringIO()
    reporter = ProgressReporter(stream=stream)

    reporter(0, "retrieve archive")
    reporter(5, "retrieve archive")
    reporter(10, "retrieve archive")
    reporter(50, "build image")
    reporter(100, "build complete")
    reporter.finish()

    assert stream.getvalue().splitlines() == [
        "  0% retrieve archive",
        " 10% retrieve archive",
        " 50% build image",
        "100% build complete",
    ]
