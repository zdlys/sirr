"""Optional expected-value rules (rules.ini) producing warnings, never decode failures.

Each section of rules.ini is one rule; the section name is a field path such
as ``header.version`` or ``items[*].value`` (``[*]`` applies the rule to every
array element). Keys:

- ``expected``: comma-separated allowed values. Enum fields match by name or
  number, booleans accept true/false spellings, integers accept decimal or
  ``0x`` hex, byte fields accept hex.
- ``min`` / ``max``: inclusive numeric range (enum fields use their number).
- ``never_decreases = true``: the value must not be smaller than in the
  previous decoded message (equal is fine), e.g. a timestamp or a counter.
  A new session starts the comparison anew (``RuleEvaluator.forget_previous``).
- ``when``: the rule applies only to messages in which this condition holds
  (``sirr.core.conditions``, D-14). The section name may then carry a label,
  ``[status.flag #valid]``, so that one field can have several rules; the
  rule's ID is ``status.flag#valid``. Every rule whose condition holds is
  checked; a rule whose condition names a field the message does not have is
  skipped. With ``never_decreases`` the value is compared with the last
  message in which the condition held.

No field names or values are built in; everything comes from the file.
"""

from __future__ import annotations

import configparser
import math
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from sirr.core.changes import FieldPath
from sirr.core.conditions import WILDCARD, Condition, ConditionError, format_path
from sirr.core.conditions import describe as describe_condition
from sirr.decoding import EnumValue, FieldValue, NormalizedStruct

_PATH_TOKEN = re.compile(r"\.?([A-Za-z_][A-Za-z0-9_]*)|\[(\d+|\*)\]")
_KNOWN_KEYS = frozenset({"expected", "min", "max", "never_decreases", "when"})
_CHECKS = _KNOWN_KEYS - {"when"}
_SECTION_NAME = re.compile(r"([^#\s]+)\s*(?:#\s*(\S*))?")
_LABEL = re.compile(r"[A-Za-z0-9_-]+")


class RulesError(Exception):
    """Raised when rules.ini is missing, unreadable or invalid."""


@dataclass(frozen=True, slots=True)
class FieldWarning:
    path: FieldPath
    message: str

    @property
    def field(self) -> str:
        return format_path(self.path)

    def __str__(self) -> str:
        return f"{self.field}: {self.message}" if self.path else self.message


@dataclass(frozen=True, slots=True)
class Rule:
    """``pattern`` is a field path in which ``WILDCARD`` matches every array index."""

    pattern: tuple[str | int, ...]
    expected: tuple[str, ...] = ()
    # int for an integral bound, so that 64-bit values are compared exactly
    minimum: int | float | None = None
    maximum: int | float | None = None
    never_decreases: bool = False
    label: str = ""  # after '#' in the section name
    when: Condition | None = None

    @property
    def id(self) -> str:
        """``field.path`` or ``field.path#label``."""
        path = format_path(self.pattern)
        return f"{path}#{self.label}" if self.label else path

    def same_check(self, other: Rule) -> bool:
        """Whether both rules expect the same of their field."""
        return (self.expected, self.minimum, self.maximum, self.never_decreases) == \
            (other.expected, other.minimum, other.maximum, other.never_decreases)


def parse_path(text: str) -> tuple[str | int, ...]:
    parts: list[str | int] = []
    position = 0
    while position < len(text):
        match = _PATH_TOKEN.match(text, position)
        if match is None:
            raise RulesError(f"invalid field path '{text}'")
        name, index = match.groups()
        if name is not None:
            # Names are separated by dots; only the first one has none.
            if match.group(0).startswith(".") != bool(parts):
                raise RulesError(f"invalid field path '{text}'")
            parts.append(name)
        else:
            parts.append(WILDCARD if index == WILDCARD else int(index))
        position = match.end()
    if not parts or not isinstance(parts[0], str) or parts[0] == WILDCARD:
        raise RulesError(f"invalid field path '{text}'")
    return tuple(parts)


def describe_rule(rule: Rule) -> dict[str, object]:
    """A rule as JSON for session.json: the field path, expected values and limits.

    A conditional rule also has its ``id``, ``label``, ``when`` (the text) and
    ``condition`` (the parsed condition as a tree).
    """
    described: dict[str, object] = {
        "field": format_path(rule.pattern),
        "expected": list(rule.expected),
        "min": rule.minimum,
        "max": rule.maximum,
        "never_decreases": rule.never_decreases,
    }
    if rule.label or rule.when is not None:
        described["id"] = rule.id
        described["label"] = rule.label or None
        described["when"] = rule.when.text if rule.when is not None else None
        described["condition"] = describe_condition(rule.when.node) if rule.when is not None else None
    return described


@dataclass(frozen=True, slots=True)
class RulesProblem:
    """A problem of a rules file: its section ("" for the file), what is wrong, and the line
    of the key it is about, else the line of the section (0 when not known)."""

    section: str
    message: str
    line: int = 0

    def __str__(self) -> str:
        return f"[{self.section}] {self.message}" if self.section else self.message


@dataclass(frozen=True, slots=True)
class RulesFile:
    """A rules file as read: its rules, every problem of it, and where each rule is."""

    rules: list[Rule]
    problems: list[RulesProblem]
    # For each rule: "" gives the line of its section, a key the line of that key.
    lines: list[dict[str, int]]


def load_rules(path: str | Path) -> list[Rule]:
    """The rules of a rules file, for a run or a send: a file with a problem is refused
    with its first problem (``sirr rules check`` lists them all)."""
    read = read_rules(path)
    if read.problems:
        raise RulesError(str(read.problems[0]))
    return read.rules


def read_rules(path: str | Path) -> RulesFile:
    """Every rule of a rules file and every problem of it, in the order of the lines. A
    section with a problem gives no rule. Raises ``RulesError`` only when the file cannot be
    read at all."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")  # also as saved by Notepad with a BOM
    except FileNotFoundError:
        raise RulesError(f"rules file not found: {path}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise RulesError(f"cannot read rules file {path}: {exc}") from exc

    layout = _Layout(text)
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(text, source=str(path))
        whole = not parser.defaults()
    except configparser.Error:
        whole = False
    problems: list[RulesProblem] = []
    failed: set[str] = set()
    if not whole:
        # The INI parser stops at the first duplicate or unreadable line. Its problems are
        # found here instead, all of them; their lines (a duplicate section: all of its
        # lines) are left out, and the rest is read again, so every other section is
        # checked too. A file the INI parser reads is never changed by this.
        problems += layout.problems
        failed = layout.failed
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read_string(layout.cleaned(), source=str(path))
        except configparser.Error as exc:
            return RulesFile([], [RulesProblem("", f"invalid INI syntax in {path}: {exc}")], [])
        if parser.defaults():
            return RulesFile([], [RulesProblem("", f"{path}: [DEFAULT] section is not supported")], [])

    rules: list[Rule] = []
    lines: list[dict[str, int]] = []
    seen: dict[str, str] = {}
    for section in parser.sections():
        places = layout.places(section)
        rule, found = _parse_rule(section, parser[section])
        problems += [RulesProblem(section, message, places.get(key) or places.get("", 0))
                     for key, message in found]
        if rule is None or section in failed:
            continue
        if rule.id in seen:
            problems.append(RulesProblem(section, f"the same rule as [{seen[rule.id]}] ({rule.id})",
                                         places.get("", 0)))
            continue
        seen[rule.id] = section
        rules.append(rule)
        lines.append(places)
    problems.sort(key=lambda problem: problem.line)
    return RulesFile(rules, problems, lines)


@dataclass
class _Section:
    name: str
    line: int
    keys: dict[str, int]  # the line of each key
    dropped: bool = False  # left out when the file is read again: [DEFAULT], a section again


class _Layout:
    """Where the sections and keys of a rules file are, and its problems as an INI file
    (a duplicate section or key, an unreadable line, a [DEFAULT] section, a line before
    the first section), found the way ``configparser`` reads it."""

    def __init__(self, text: str) -> None:
        self.lines = text.split("\n")
        self.sections: list[_Section] = []
        self.problems: list[RulesProblem] = []
        self.failed: set[str] = set()  # sections with a duplicate key or an unreadable line
        self.blank: set[int] = set()  # the line numbers left out when the file is read again
        first: dict[str, _Section] = {}
        section: _Section | None = None
        key: str | None = None  # the key whose value can go on in more indented lines
        drop_key = False  # ... when that value is left out
        indent = 0
        outside = False
        for number, line in enumerate(self.lines, start=1):
            clean = line.strip()
            if not clean or clean.startswith(("#", ";")):
                continue
            level = len(line) - len(line.lstrip())
            if section is not None and key and level > indent:
                if drop_key or section.dropped:
                    self.blank.add(number)
                continue
            indent = level
            header = configparser.ConfigParser.SECTCRE.match(clean)
            if header:
                name = header.group("header")
                section, key, drop_key = _Section(name, number, {}), None, False
                self.sections.append(section)
                if name == configparser.DEFAULTSECT:
                    section.dropped = True
                    self.problems.append(RulesProblem(name, "section is not supported: each section is "
                                                      "the field of a rule, such as [header.version]", number))
                elif name in first:
                    section.dropped = True
                    path = name.split("#")[0].strip()
                    self.problems.append(RulesProblem(
                        name, f"the section is already on line {first[name].line}: for several rules on "
                        f"one field, give each section its own label, such as [{path} #label]", number))
                else:
                    first[name] = section
                if section.dropped:
                    self.blank.add(number)
                continue
            if section is None:
                if not outside:
                    self.problems.append(RulesProblem("", f"'{clean}' is before the first [section]: each rule "
                                                      "starts with its field in brackets, such as [header.version]",
                                                      number))
                    outside = True
                self.blank.add(number)
                continue
            option = configparser.ConfigParser.OPTCRE.match(clean)
            name = option.group("option").rstrip().lower() if option else ""
            if section.dropped:
                self.blank.add(number)
                key = name if option else key
            elif not name:
                self.problems.append(RulesProblem(section.name, f"cannot read '{clean}': each line of a rule "
                                                  "is key = value", number))
                self.failed.add(section.name)
                self.blank.add(number)
                key, drop_key = (None, False) if option else (key, True)
            elif name in section.keys:
                self.problems.append(RulesProblem(section.name, f"{name} is given twice (first on line "
                                                  f"{section.keys[name]}): give each key once", number))
                self.failed.add(section.name)
                self.blank.add(number)
                key, drop_key = name, True
            else:
                section.keys[name] = number
                key, drop_key = name, False

    def cleaned(self) -> str:
        """The text without the lines of the problems, each left empty (the lines keep their numbers)."""
        return "\n".join("" if number in self.blank else line
                         for number, line in enumerate(self.lines, start=1))

    def places(self, name: str) -> dict[str, int]:
        """The line of a section (key "") and of each of its keys; the first section of that name."""
        for section in self.sections:
            if section.name == name and not section.dropped:
                return {"": section.line, **section.keys}
        return {}


def split_section(section: str) -> tuple[tuple[str | int, ...], str]:
    """The field path and the label of a section name such as ``status.flag #valid``."""
    match = _SECTION_NAME.fullmatch(section.strip())
    if match is None:
        raise RulesError(f"[{section}] expected a field path, optionally followed by #label")
    path, label = match.group(1), match.group(2)
    if label is not None and not _LABEL.fullmatch(label):
        raise RulesError(f"[{section}] a label after # is letters, digits, _ and -, "
                         f"such as [{path} #valid]")
    return parse_path(path), label or ""


def _parse_rule(section: str, values: configparser.SectionProxy) -> tuple[Rule | None, list[tuple[str, str]]]:
    """The rule of a section, None when it has a problem; and every problem of it, each with
    the key it is about ("" for the section)."""
    problems: list[tuple[str, str]] = []
    unknown = [key for key in values if key not in _KNOWN_KEYS]
    problems += [(key, f"unknown key '{key}'") for key in unknown]
    if not unknown and not set(values) & _CHECKS:
        problems.append(("", "needs at least one of: expected, min, max, never_decreases"))
    pattern: tuple[str | int, ...] | None = None
    label = ""
    try:
        pattern, label = split_section(section)
    except RulesError as exc:
        problems.append(("", str(exc).removeprefix(f"[{section}] ")))
    when = None
    if "when" in values and pattern is not None:
        try:
            when = Condition.build(values["when"], pattern)
        except ConditionError as exc:
            problems.append(("when", f"when: {exc}"))

    expected: tuple[str, ...] = ()
    if "expected" in values:
        expected = tuple(item.strip() for item in values["expected"].split(","))
        if not all(expected):
            problems.append(("expected", f"expected: empty value in '{values['expected']}'"))
    bounds: list[int | float | None] = []
    for key in ("min", "max"):
        try:
            bounds.append(_parse_bound(key, values.get(key)))
        except RulesError as exc:
            problems.append((key, str(exc)))
            bounds.append(None)
    minimum, maximum = bounds
    if minimum is not None and maximum is not None and minimum > maximum:
        problems.append(("min", "min must not be greater than max"))
    never_decreases = False
    if "never_decreases" in values:
        state = configparser.ConfigParser.BOOLEAN_STATES.get(values["never_decreases"].strip().lower())
        if state is None:
            problems.append(("never_decreases", "never_decreases: expected true or false, "
                             f"got '{values['never_decreases']}'"))
        else:
            never_decreases = state
    if problems or pattern is None:
        return None, problems
    return Rule(pattern, expected, minimum, maximum, never_decreases, label, when), problems


def _parse_bound(key: str, value: str | None) -> int | float | None:
    if value is None:
        return None
    try:
        if _looks_integral(value):
            return int(value, 0)
        number = float(value)
    except ValueError:
        raise RulesError(f"{key}: expected a number, got '{value}'") from None
    if not math.isfinite(number):
        raise RulesError(f"{key}: must be finite, got '{value}'")
    return number


def _looks_integral(value: str) -> bool:
    return bool(re.fullmatch(r"[+-]?(0[xX][0-9a-fA-F]+|\d+)", value.strip()))


class RuleEvaluator:
    """Checks normalized messages against rules. Never raises for message content.

    Also tracks which rules have never found their field in any evaluated
    message (for a conditional rule: the field and every field of its
    condition), which usually means a mistyped path. Not thread-safe: use it
    from a single thread.
    """

    def __init__(self, rules: Sequence[Rule]) -> None:
        self._rules = tuple(rules)
        self._matched = [False] * len(self._rules)
        self._unmatched = tuple(rule.id for rule in self._rules)
        # The positions of [*] in each rule's path: their indexes bind [*] in its condition.
        self._stars = tuple(tuple(i for i, part in enumerate(rule.pattern) if part == WILDCARD)
                            for rule in self._rules)
        self._ordered = any(rule.never_decreases and rule.when is None for rule in self._rules)
        # never_decreases: the values of the previous evaluated message, per rule and field
        self._previous: dict[tuple[int, FieldPath], int | float] = {}
        # ... and for a conditional rule, of the last message in which its condition held
        self._previous_when: dict[tuple[int, FieldPath], int | float] = {}

    def __bool__(self) -> bool:
        return bool(self._rules)

    def copy(self) -> RuleEvaluator:
        """An evaluator with the same rules and the same state, which changes apart from this one."""
        other = RuleEvaluator.__new__(RuleEvaluator)
        other._rules, other._stars, other._ordered = self._rules, self._stars, self._ordered
        other._matched, other._unmatched = list(self._matched), self._unmatched
        other._previous, other._previous_when = dict(self._previous), dict(self._previous_when)
        return other

    def forget_previous(self) -> None:
        """Forget the values ``never_decreases`` compares with: the next message has no message
        before it (a new session). Which rules have matched a field is kept."""
        self._previous = {}
        self._previous_when = {}

    @property
    def unmatched(self) -> tuple[str, ...]:
        """IDs of the rules that have not matched a field in any message so far."""
        return self._unmatched

    def evaluate(self, message: NormalizedStruct) -> tuple[FieldWarning, ...]:
        warnings: list[FieldWarning] = []
        newly_matched = False
        current: dict[tuple[int, FieldPath], int | float] = {}
        for index, rule in enumerate(self._rules):
            when = rule.when
            stars = self._stars[index]
            for path, value in _resolve(message, rule.pattern, ()):
                if when is not None:
                    holds = when.test(message, [path[i] for i in stars] if stars else ())
                    if holds is None:
                        continue  # a field of the condition is not in this message
                    if not self._matched[index]:
                        self._matched[index] = newly_matched = True
                    if not holds:
                        continue
                elif not self._matched[index]:
                    self._matched[index] = newly_matched = True
                problem = _check(rule, value)
                if problem is None and rule.never_decreases:
                    if when is None:
                        problem = self._check_order(index, path, value, self._previous, current)
                    else:
                        problem = self._check_order(index, path, value, self._previous_when,
                                                    self._previous_when)
                if problem is not None:
                    if when is not None:
                        problem = f"{problem} (when {when.text})"
                    warnings.append(FieldWarning(path, problem))
        if self._ordered:
            self._previous = current
        if newly_matched:
            self._unmatched = tuple(
                rule.id for rule, matched in zip(self._rules, self._matched, strict=True) if not matched
            )
        return tuple(warnings)

    @staticmethod
    def _check_order(index: int, path: FieldPath, value: FieldValue,
                     previous: dict[tuple[int, FieldPath], int | float],
                     current: dict[tuple[int, FieldPath], int | float]) -> str | None:
        number = _numeric(value)
        if number is None:
            return f"{_describe(value)}: never_decreases needs a numeric value"
        if isinstance(number, float) and math.isnan(number):
            return None
        before = previous.get((index, path))
        current[(index, path)] = number
        if before is not None and number < before:
            return f"{_describe(value)}: went back from {_format_bound(before)}"
        return None


def _resolve(
    value: FieldValue, pattern: tuple[str | int, ...], path: FieldPath
) -> Iterator[tuple[FieldPath, FieldValue]]:
    """Yield the fields matching ``pattern``. Missing fields match nothing."""
    if not pattern:
        yield path, value
        return
    head, rest = pattern[0], pattern[1:]
    if head == WILDCARD:
        if isinstance(value, list):
            for index, item in enumerate(value):
                yield from _resolve(item, rest, path + (index,))
    elif isinstance(head, int):
        if isinstance(value, list) and head < len(value):
            yield from _resolve(value[head], rest, path + (head,))
    elif isinstance(value, NormalizedStruct) and head in value.fields:
        yield from _resolve(value.fields[head], rest, path + (head,))


def accepts(rule: Rule, value: FieldValue) -> bool:
    """Whether the value passes the rule's expected values and limits (not never_decreases)."""
    return _check(rule, value) is None


def _check(rule: Rule, value: FieldValue) -> str | None:
    if isinstance(value, (NormalizedStruct, list)):
        kind = "a structure" if isinstance(value, NormalizedStruct) else "an array"
        return f"rule cannot be applied to {kind}"
    shown = _describe(value)
    if rule.expected and not any(_matches(item, value) for item in rule.expected):
        allowed = ", ".join(rule.expected)
        prefix = "expected" if len(rule.expected) == 1 else "expected one of"
        return f"{shown}: {prefix} {allowed}"
    if rule.minimum is None and rule.maximum is None:
        return None
    number = _numeric(value)
    if number is None:
        return f"{shown}: range rule needs a numeric value"
    if isinstance(number, float) and math.isnan(number):
        return f"{shown}: not a number"
    if rule.minimum is not None and number < rule.minimum:
        return f"{shown}: below minimum {_format_bound(rule.minimum)}"
    if rule.maximum is not None and number > rule.maximum:
        return f"{shown}: above maximum {_format_bound(rule.maximum)}"
    return None


def _matches(item: str, value: FieldValue) -> bool:
    if isinstance(value, EnumValue):
        return item == value.name or _parse_int(item) == value.value
    if isinstance(value, bool):
        state = configparser.ConfigParser.BOOLEAN_STATES.get(item.lower())
        return state is value
    if isinstance(value, int):
        return _parse_int(item) == value
    if isinstance(value, float):
        try:
            return float(item) == value
        except ValueError:
            return False
    if isinstance(value, str):
        return _unquote(item) == value
    if isinstance(value, bytes):
        try:
            return bytes.fromhex(item.removeprefix("0x")) == value
        except ValueError:
            return False
    return value is None and item.lower() in ("none", "null")


def _parse_int(item: str) -> int | None:
    try:
        return int(item, 0)
    except ValueError:
        return None


def _unquote(item: str) -> str:
    if len(item) >= 2 and item[0] == item[-1] and item[0] in "'\"":
        return item[1:-1]
    return item


def _numeric(value: FieldValue) -> int | float | None:
    """The value as a number; integers stay int (exact, unlike float beyond 2**53)."""
    if isinstance(value, EnumValue):
        return value.value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return None


def _describe(value: FieldValue) -> str:
    if isinstance(value, EnumValue):
        return f"{value.name} ({value.value})"
    if isinstance(value, bytes):
        return value.hex(" ") or "(empty)"
    return repr(value) if isinstance(value, str) else str(value)


def _format_bound(bound: int | float) -> str:
    if isinstance(bound, int):
        return str(bound)
    return str(int(bound)) if bound.is_integer() else str(bound)
