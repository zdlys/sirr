"""#2: a command that meets a data folder of 0.18 or before asks "Migrate now? [Y/n]" in a
terminal and goes on after a yes; n, or no terminal, changes nothing and stops as before."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import subprocess_env
from sirr.cli.common import MIGRATION_LINES, migration_question_lines
from sirr.protocols.library import DataFolder
from sirr.protocols.migrate import needs_migration, plan
from test_migrate import _old_data_folder

if sys.platform == "win32":
    pytest.skip("pseudo-terminals require POSIX", allow_module_level=True)

import pty  # noqa: E402

from test_terminal_pty import PtyProcess  # noqa: E402

TODAY = b"is from a version before 0.19 (it has configs/): run sirr migrate first"
QUESTION = b"Migrate now? [Y/n]"


@pytest.fixture
def old(data_folder: Path) -> DataFolder:
    return _old_data_folder(data_folder)


def _state(data: DataFolder) -> list[str]:
    return sorted(str(path.relative_to(data.root)) for path in data.root.rglob("*"))


def _answer(arguments: list[str], answer: bytes) -> tuple[int, str]:
    """Run ``sirr ARGUMENTS`` on a pseudo-terminal, answer the question; exit code and output."""
    process = PtyProcess([sys.executable, "-m", "sirr", *arguments])
    try:
        assert process.read_until(QUESTION, timeout=30), process.text.decode(errors="replace")
        process.write(answer + b"\r")
        code = process.wait(timeout=60)
        return code, process.text.decode(errors="replace").replace("\r\n", "\n")
    finally:
        process.close()


def test_the_question_shows_the_changes_and_n_changes_nothing(old: DataFolder) -> None:
    before = _state(old)
    code, text = _answer(["protocol", "list"], b"n")
    assert code == 1
    question = text.split("Migrate now?")[0]
    assert f"The data folder {old.root} is from a version before 0.19 (it has configs/)." in question
    assert "sirr migrate would do:\n  saved/demo-b.run: demo --port 5006 --rules demo-b\n" in question
    # Kept short: 8 changes, 5 shown and the rest counted; the trash and the recordings always.
    assert "  ... and 3 more (sirr migrate --dry-run lists them all)\n" in question
    assert "  configs/ and rules/ -> .trash/<time>-migrate/\n  recordings/ stays as it is" in question
    assert "Note: demo-b and demo are both demo and their settings differ" in question
    assert "Nothing is deleted: the old files go to the trash of the data folder." in question
    # n: the message and the exit code of today, and nothing changed (not even settings.ini).
    after = text.split("Migrate now?")[1]
    assert TODAY.decode() in after and "PROTOCOL" not in after
    assert _state(old) == before and needs_migration(old)


def test_enter_migrates_and_the_command_goes_on(old: DataFolder) -> None:
    code, text = _answer(["protocol", "list"], b"")
    assert code == 0, text
    after = text.split("Migrate now? [Y/n]")[1]
    assert f"Migrated. Moved configs/ and rules/ to {old.root / '.trash'}" in after
    # The command the user typed goes on: the protocols, with the rules files that moved.
    assert "PROTOCOL" in after and "demo-b, demo, old" in after
    assert TODAY.decode() not in after
    assert not needs_migration(old)
    (trash,) = (old.root / ".trash").glob("*-migrate")
    assert (trash / "configs" / "demo.config.ini").is_file() and (trash / "rules" / "old.rules.ini").is_file()
    assert (old.saved / "demo.run").read_text(encoding="utf-8") == "demo --port 5000\n"
    assert (old.recordings / "demo").is_dir()  # recordings are not touched


def test_y_migrates_and_the_command_goes_on(old: DataFolder) -> None:
    code, text = _answer(["saved"], b"y")
    assert code == 0, text
    after = text.split("Migrate now? [Y/n]")[1]
    assert "Migrated." in after and "demo-b" in after and "demo --port 5100 --rules old" in after
    assert not needs_migration(old)


@pytest.mark.parametrize("stdin_is_a_terminal", [False, True])
def test_no_question_without_a_terminal(old: DataFolder, stdin_is_a_terminal: bool) -> None:
    # A script, a pipe, a scheduled task: today's message and exit code, nothing asked or changed.
    # Output into a pipe is enough, even when the input is a terminal.
    before = _state(old)
    master, slave = pty.openpty()
    try:
        result = subprocess.run([sys.executable, "-m", "sirr", "protocol", "list"],
                                stdin=slave if stdin_is_a_terminal else subprocess.DEVNULL,
                                capture_output=True, env=subprocess_env(), timeout=60)
    finally:
        os.close(master)
        os.close(slave)
    assert result.returncode == 1
    assert result.stdout == b""
    assert result.stderr.decode().strip() == (
        f"sirr: the data folder {old.root} is from a version before 0.19 (it has configs/): "
        "run sirr migrate first (sirr migrate --dry-run shows what it changes)")
    assert _state(old) == before


def test_the_lines_are_kept_short(old: DataFolder) -> None:
    planned = plan(old)
    lines = migration_question_lines(old, planned.lines, planned.problems)
    shown = [line for line in lines if line.startswith("  ")]
    assert len(shown) == MIGRATION_LINES + 2
    few = migration_question_lines(old, planned.lines[-4:], [])
    assert [line.strip() for line in few if line.startswith("  ")] == planned.lines[-4:]
    many = migration_question_lines(old, planned.lines, [f"problem {n}" for n in range(5)])
    assert [line for line in many if line.startswith("Note:")] == \
        ["Note: problem 0", "Note: problem 1", "Note: problem 2", "Note: ... and 2 more"]
