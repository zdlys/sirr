"""What the commands share: exit codes, the data folder, choosing a protocol or a session."""

from __future__ import annotations

import os
import sys
from collections.abc import MutableMapping
from pathlib import Path

from sirr.protocols.library import DataFolder, data_directory
from sirr.recording.session import is_session_directory, session_order
from sirr.report import is_session
from sirr.run.runspec import split_run_name


def use_package_tools(executable: str = sys.executable,
                      environ: MutableMapping[str, str] = os.environ) -> list[str]:
    """Put the Kaitai compiler and the Java runtime of the Windows user package first on PATH.

    The package keeps them in ``<install>\\tools`` next to ``<install>\\python\\python.exe``.
    Its ``sirr.exe`` launcher did this alone, so ``python -m sirr`` (the VS Code extension's
    way to start SIRR) did not find the compiler. Returns the folders put on PATH; outside the
    package there are none and nothing changes.
    """
    tools = Path(executable).absolute().parent.parent / "tools"
    found = [str(folder) for folder in (tools / "kaitai-struct-compiler" / "bin", tools / "jre" / "bin")
             if folder.is_dir()]
    if not found:
        return []
    current = environ.get("PATH", "")
    missing = [folder for folder in found if folder not in current.split(os.pathsep)]
    if missing:
        environ["PATH"] = os.pathsep.join([*missing, current]) if current else os.pathsep.join(missing)
    if (tools / "jre").is_dir():
        environ["JAVA_HOME"] = str(tools / "jre")
    return found


def use_utf8_output(windows: bool = sys.platform == "win32") -> list[str]:
    """Write stdout and stderr in UTF-8 on Windows when they go to a pipe or a file.

    A Windows console takes any character, but a pipe or a file gets the ANSI code page
    (cp1252): a character outside it (the terminal's ▸ ● ⚠, an arrow in a message)
    stopped the command with UnicodeEncodeError, and one inside it (µ, —) reached the VS Code
    extension and the run logs, which read UTF-8, as another character. Returns the names of
    the streams changed; elsewhere, and on a console, nothing changes.
    """
    changed = []
    if not windows:
        return changed
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "").replace("_", "")
        if encoding in ("utf8", "") or not hasattr(stream, "reconfigure"):
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (OSError, ValueError):
            continue
        changed.append(name)
    return changed


PROG_NAME = "sirr"


EXIT_OK = 0


EXIT_CONFIG_ERROR = 1


EXIT_USAGE = 2


EXIT_STARTUP_ERROR = 3


EXIT_SHUTDOWN_INCOMPLETE = 4


def data_folder() -> DataFolder:
    """The data folder, created with the demo protocols and the settings file on first use.

    A folder of a version before 0.19 (it has ``configs/``) stops every command
    but ``sirr migrate`` (D-24): ``MigrationNeeded``, which ``main`` reports. In a
    terminal the command first asks whether to migrate it now (#2); after a yes it goes on.
    """
    from sirr.protocols.migrate import MigrationNeeded, needs_migration

    data = DataFolder(data_directory())
    if needs_migration(data) and not _migrated_after_question(data):
        raise MigrationNeeded(data)
    data.ensure()
    return data


# The changes shown before "Migrate now?": at most this many lines; sirr migrate --dry-run lists all.
MIGRATION_LINES = 6
MIGRATION_NOTES = 3


def _can_ask() -> bool:
    """A person can answer: standard input and output are a terminal."""
    try:
        return bool(sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty())
    except (AttributeError, ValueError, OSError):
        return False


def migration_question_lines(data: DataFolder, lines: list[str], problems: list[str]) -> list[str]:
    """What a command shows before "Migrate now? [Y/n]": the lines of ``sirr migrate --dry-run``,
    kept short (the last two, the trash and the recordings, always), and its notes."""
    changes, tail = lines[:-2], lines[-2:]
    if len(changes) > MIGRATION_LINES:
        more = len(changes) - (MIGRATION_LINES - 1)
        changes = [*changes[:MIGRATION_LINES - 1],
                   f"... and {more} more ({PROG_NAME} migrate --dry-run lists them all)"]
    shown = [f"The data folder {data.root} is from a version before 0.19 (it has configs/).",
             f"{PROG_NAME} migrate would do:", *(f"  {line}" for line in [*changes, *tail])]
    shown += [f"Note: {problem}" for problem in problems[:MIGRATION_NOTES]]
    if len(problems) > MIGRATION_NOTES:
        shown.append(f"Note: ... and {len(problems) - MIGRATION_NOTES} more")
    shown.append("Nothing is deleted: the old files go to the trash of the data folder.")
    return shown


def _migrated_after_question(data: DataFolder) -> bool:
    """#2: in a terminal, show what ``sirr migrate`` would do and ask; Enter or y migrates.

    Without a terminal (a script, a pipe, a scheduled task, the report server, VS Code)
    nothing is asked and nothing changes: False, and the command stops as before. n also
    changes nothing. True when the folder was migrated and the command can go on.
    """
    from sirr.protocols.migrate import migrate, plan

    if not _can_ask():
        return False
    planned = plan(data)  # nothing is changed before the answer
    for line in migration_question_lines(data, planned.lines, planned.problems):
        print(line)
    try:
        answer = input("Migrate now? [Y/n] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        answer = "n"
    if answer not in ("", "y", "yes"):
        return False
    try:
        data.ensure()  # as sirr migrate does
        result = migrate(data)
    except OSError as exc:
        print(f"{PROG_NAME}: the migration stopped: {exc}", file=sys.stderr)
        return False
    print(f"Migrated. {result.lines[-1]}", flush=True)
    return True


def _recording_folders(data: DataFolder, name: str) -> list[Path]:
    """The recording folders ``name`` stands for: ``meter@5005`` is one folder; ``meter`` is
    every port of meter (``meter@*``), and the folder ``meter`` itself when a version before
    0.19 recorded it."""
    if not data.recordings.is_dir():
        return []
    if split_run_name(name) is not None:
        folder = data.recordings / name
        return [folder] if folder.is_dir() else []
    folders = [path for path in data.recordings.iterdir()
               if path.is_dir() and (split_run_name(path.name) or (path.name,))[0] == name]
    return sorted(folders)


def _sessions_of(name: str) -> tuple[list[Path], list[Path]]:
    """The recording folders of a protocol (or of ``protocol@port``) and their sessions,
    newest first."""
    folders = _recording_folders(DataFolder(data_directory()), name)
    sessions = [path for folder in folders for path in folder.iterdir() if is_session_directory(path)]
    return folders, sorted(sessions, key=session_order, reverse=True)


def _session_line(number: int, path: Path, with_folder: bool) -> str:
    """One line of the session list: number, start, messages, state."""
    import json
    import time

    try:
        info = json.loads((path / "session.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    count = (info.get("counters") or {}).get("recorded")
    if info.get("end"):
        state = "ended properly"
    else:
        try:
            recent = time.time() - (path / "session.json").stat().st_mtime < 30
        except OSError:
            recent = False
        state = "still recording" if recent else "not shut down properly"
    messages = f"{count:>10,} messages" if isinstance(count, int) else ""
    shown = f"{path.parent.name}/{path.name}" if with_folder else path.name
    return f"  {number:>3}  {shown:<32} {messages}   {state}"


def _no_sessions(name: str) -> str:
    data = DataFolder(data_directory())
    if split_run_name(name) is None and not data.protocol_folder(name).is_dir():
        known = ", ".join(data.protocol_names()) or "none"
        return f"there is no protocol {name!r} and no recording of it (protocols: {known}); {SESSION_FORMS}"
    return f"no session recorded yet for {name} (in {data.recordings})"


def _choose_session(name: str) -> Path | str:
    """A session of a protocol (or ``protocol@port``): the only one, or one chosen from a
    list; or an error."""
    folders, sessions = _sessions_of(name)
    if not sessions:
        return _no_sessions(name)
    if len(sessions) == 1:
        return sessions[0]
    if not sys.stdin.isatty():
        print(f"Using the newest session of {name}: {sessions[0].parent.name}/{sessions[0].name} "
              f"(choose another by giving its folder)", file=sys.stderr)
        return sessions[0]
    print(f"Sessions of {name} (newest first):")
    for number, path in enumerate(sessions, start=1):
        print(_session_line(number, path, len(folders) > 1))
    try:
        answer = input(f"Choose 1-{len(sessions)} (Enter: 1): ").strip()
    except (EOFError, KeyboardInterrupt):
        return "nothing chosen"
    if not answer:
        return sessions[0]
    if answer.isdigit() and 1 <= int(answer) <= len(sessions):
        return sessions[int(answer) - 1]
    return f"not a choice: {answer!r}"


SESSION_FORMS = ("give RUN/SESSION as SIRR prints it (meter@5005/20261124-145800), RUN alone for its "
                 "sessions (meter@5005, or a protocol for all its ports), or a session folder")
# The most sessions of a run that an error names.
_SESSIONS_NAMED = 10


def _run_and_session(text: str) -> tuple[str, str] | None:
    """``("meter@5005", "20261124-145800")`` for RUN/SESSION as SIRR prints it (a backslash
    too); None for any other text."""
    from sirr.protocols.library import RECORDING_NAME

    parts = text.replace("\\", "/").split("/")
    if len(parts) == 2 and all(RECORDING_NAME.fullmatch(part) for part in parts):
        return parts[0], parts[1]
    return None


def _no_such_session(text: str, run: str | None = None) -> str:
    """The error of a session name that matches nothing: the forms, and the sessions of the run
    when it exists."""
    if run is None:
        return f"not a session folder: {text}; {SESSION_FORMS}"
    message = f"no session {text}: {SESSION_FORMS}"
    folder = DataFolder(data_directory()).recordings / run
    if not folder.is_dir():
        return message
    sessions = sorted((path.name for path in folder.iterdir() if is_session_directory(path)),
                      key=lambda name: session_order(folder / name), reverse=True)
    if not sessions:
        return f"{message}; {run} has no session"
    more = f" and {len(sessions) - _SESSIONS_NAMED} more" if len(sessions) > _SESSIONS_NAMED else ""
    return f"{message}; the sessions of {run} (newest first): {', '.join(sessions[:_SESSIONS_NAMED])}{more}"


def _session_argument(text: str, newest: bool = True) -> Path | str:
    """The session ``text`` names, in each form a command takes a session: a session folder;
    RUN/SESSION as SIRR prints it (``meter@5005/20261124-145800``) in the data folder's
    recordings; or RUN alone (``meter@5005``, ``port-5005-unmatched``, or a protocol for all
    its ports): its only session, else one chosen from a list in a terminal and the newest
    elsewhere. ``newest`` False: RUN alone outside a terminal is refused (``sirr session
    delete`` never takes the newest without a question). Or an error message."""
    path = Path(text)
    if path.is_dir():
        return path if is_session(path) else f"not a session folder: {path}"
    named = _run_and_session(text)
    if named is not None:
        folder = DataFolder(data_directory()).recordings / named[0] / named[1]
        return folder if is_session_directory(folder) else _no_such_session(text, named[0])
    if path.parent == Path(".") and path.suffix == "":
        if not newest and not sys.stdin.isatty():
            return (f"give the session to delete: its folder, or RUN/SESSION (meter@5005/20261124-145800); a "
                    f"protocol's sessions are listed to choose from only in a terminal")
        return _choose_session(text)
    return _no_such_session(text)


def _silence_stdout() -> None:
    import os

    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    except (OSError, ValueError):
        pass


def _protocol_argument(data: DataFolder, name: str) -> str:
    """An installed protocol, by its name; or an error message (a path is refused, D-19)."""
    path = Path(name)
    known = ", ".join(data.protocol_names()) or "none"
    if path.suffix or path.parent != Path("."):
        return (f"a protocol is given by its name, not as a file (the protocols are in "
                f"{data.protocols}; there are: {known})")
    if not data.protocol_folder(name).is_dir():
        if (data.saved / f"{name}.run").is_file():
            # A config of 0.18 that sirr migrate turned into a saved run (D-24, rule 4).
            return (f"{name} was a config; it is the saved run {name} now: {PROG_NAME} run --saved {name} "
                    f"(saved/{name}.run holds the command)")
        return f"no protocol {name!r} in {data.protocols} (there are: {known})"
    return name


def _protocol_list(data: DataFolder) -> str:
    """The protocols of the data folder, for a command given without a name."""
    names = data.protocol_names()
    if not names:
        return f"No protocols yet in {data.protocols}. Add one first: {PROG_NAME} protocol add FILE"
    lines = ["Your protocols:"]
    for name in names:
        ports = ", ".join(map(str, data.recorded_ports(name)))
        lines.append(f"  {name:<20} {'recorded on port ' + ports if ports else ''}".rstrip())
    return "\n".join(lines)


def _print_session(session: Path | None) -> None:
    print(f"Session: {session}")
    print(f'View it: {PROG_NAME} report "{session}"')
