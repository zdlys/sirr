"""The rules file of a protocol: a template with every field, and checking a file against the schema.

The template lists every field of the schema with what it holds, each as a
commented-out rule; removing the ``;`` of a rule's lines turns it on. The check
reads a rules file with the monitor's own parser and then compares every rule
with the schema: fields that do not exist (with the closest names), enum values
the enum does not have, limits on fields that are not numbers, ``min`` above
``max``. Conditional rules (``when``) are checked and analysed by
``sirr.protocols.rules_analysis``. Each problem is an error, a warning or a
note (info); only errors make the check fail.
"""

from __future__ import annotations

import configparser
import difflib
from dataclasses import dataclass
from pathlib import Path

from sirr.core.rules import WILDCARD, Rule, RulesError, format_path, read_rules
from sirr.protocols.rules_analysis import Table, analyse, check_condition, decision_tables
from sirr.protocols.schema import SchemaField


def rules_template(protocol: str, fields: list[SchemaField]) -> str:
    lines = [
        f"; Expected-value rules of protocol {protocol}, made by sirr protocol add.",
        "; Every field is listed below with what it holds, its rule commented out.",
        "; To check a field, remove the ';' before its [section] and the keys you use:",
        ";   expected  allowed values, comma-separated (enums by name or number,",
        ";             booleans true/false, integers decimal or 0x hex, bytes as hex)",
        ";   min, max  inclusive limits for numbers (enums use their number)",
        ";   never_decreases = true  the value must not be smaller than in the",
        ";             previous message (a timestamp or a counter)",
        ";   when      the rule applies only when this condition holds, e.g.",
        ";             when = mode in (IDLE, ACTIVE) and level >= 3",
        ";             (== != < <= > >=, in (A, B), not in (A, B), and, or, not)",
        "; Several rules for one field: give each section a label, [field #name].",
        "; A value outside the rule gives a warning; the message still counts as decoded.",
        "; Check the file with: sirr rules check " + protocol + " (--table: as tables)",
        "",
    ]
    for item in fields:
        if item.is_structure:
            lines += [f"; ===== {item.path} ({'one of several structures' if item.type_name == 'switch' else 'structure'}, "
                      f"{item.fields} field{'s' if item.fields != 1 else ''}) =====", ""]
            continue
        note = " (not in every message)" if item.conditional else ""
        lines.append(f"; {item.path}   {item.describe()}{note}")
        lines.append(f";[{item.path}]")
        if item.kind == "enum":
            lines.append(";expected = " + ", ".join(name for name, _ in item.enum_values))
        elif item.kind == "boolean":
            lines.append(";expected = true")
        elif item.kind in ("integer", "float"):
            lines += [";min =", ";max =", ";never_decreases = true"]
        elif item.kind == "computed":
            lines.append(";expected =")
        else:
            lines.append(";expected =")
        lines.append("")
    return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class Problem:
    line: int  # 0 when unknown
    section: str
    message: str
    severity: str = "error"  # error, warning, info

    def __str__(self) -> str:
        where = f"line {self.line}" if self.line else "file"
        prefix = "" if self.severity == "error" else f"{'note' if self.severity == 'info' else 'warning'}: "
        section = f"[{self.section}]  " if self.section else ""
        return f"  {where:<9} {section}{prefix}{self.message}"

    def as_json(self) -> dict[str, object]:
        return {"line": self.line or None, "section": self.section, "severity": self.severity,
                "message": self.message}


@dataclass(frozen=True, slots=True)
class CheckResult:
    problems: list[Problem]
    rules: int  # rules read
    tables: list[Table] | None = None  # decision tables, when asked for

    @property
    def errors(self) -> list[Problem]:
        return [problem for problem in self.problems if problem.severity == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        """``OK: 3 rules active`` or ``2 problems found``, with the warnings and notes counted."""
        def count(number: int, word: str) -> str:
            return f"{number} {word}{'s' if number != 1 else ''}"

        others = [count(n, word) for n, word in (
            (sum(p.severity == "warning" for p in self.problems), "warning"),
            (sum(p.severity == "info" for p in self.problems), "note")) if n]
        extra = f" ({', '.join(others)})" if others else ""
        if self.errors:
            return f"{count(len(self.errors), 'problem')} found{extra}"
        return f"OK: {count(self.rules, 'rule')} active{extra}"

    def as_json(self) -> dict[str, object]:
        data: dict[str, object] = {"ok": self.ok, "rules": self.rules,
                                   "problems": [problem.as_json() for problem in self.problems]}
        if self.tables is not None:
            data["tables"] = [table.as_json() for table in self.tables]
        return data


def check_rules(path: Path, fields: list[SchemaField] | None, table: str | None = None) -> CheckResult:
    """Problems of a rules file; with ``fields`` (the schema's), against the schema too.

    Every problem of the file is listed: those of its syntax, and for the rules that could
    be read, those against the schema. Each is on the line of the key it is about, else of
    its section. With ``table`` ("" for every field, or a field path), the result also holds
    the decision tables of the rules (none while the file has a syntax problem).
    """
    try:
        read = read_rules(path)
    except RulesError as exc:
        return CheckResult([Problem(0, "", str(exc))], 0)
    rules = read.rules
    problems = [Problem(problem.line, problem.section, problem.message) for problem in read.problems]
    places = {rule.id: where for rule, where in zip(rules, read.lines, strict=True)}
    lines = {rule_id: where.get("", 0) for rule_id, where in places.items()}
    by_path = {item.path: item for item in fields} if fields is not None else None
    tables = decision_tables(rules, table or None, by_path) if table is not None and not problems else None
    for item in tables or []:
        for row in item.rows:
            row.line = lines.get(row.rule)
    if by_path is None:
        return CheckResult(problems, len(rules), tables)
    known: list[Rule] = []
    for rule in rules:
        text = _section_name(rule)
        general = format_path(tuple(WILDCARD if isinstance(p, int) else p for p in rule.pattern))
        where = places[rule.id]
        line = where.get("", 0)
        item = by_path.get(general)
        if item is None:
            close = difflib.get_close_matches(general, list(by_path), n=1, cutoff=0.6)
            hint = f" (did you mean {close[0]}?)" if close else ""
            problems.append(Problem(line, text, f"no such field in the schema{hint}"))
            continue
        found = _check_values(rule, item, text, where)
        found += [Problem(where.get("when", line), text, finding.message, finding.severity)
                  for finding in check_condition(rule, by_path)]
        problems += found
        if not any(problem.severity == "error" for problem in found):
            known.append(rule)
    problems.sort(key=lambda problem: problem.line)
    problems += [Problem(lines.get(finding.rule.id, 0), _section_name(finding.rule), finding.message,
                         finding.severity) for finding in analyse(known, by_path)]
    return CheckResult(problems, len(rules), tables)


def _section_name(rule: Rule) -> str:
    path = format_path(rule.pattern)
    return f"{path} #{rule.label}" if rule.label else path


def _check_values(rule: Rule, item: SchemaField, text: str, where: dict[str, int]) -> list[Problem]:
    """The problems of a rule against its field, each on the line of its key (``where``)."""
    def at(*keys: str) -> int:
        return next((where[key] for key in keys if key in where), where.get("", 0))

    problems = []
    if item.is_structure:
        return [Problem(at(), text, "is a structure: rules apply to the fields inside it")]
    numeric = item.kind in ("integer", "float", "enum")
    if (rule.minimum is not None or rule.maximum is not None) and not numeric and item.kind != "computed":
        problems.append(Problem(at("min", "max"), text, f"min/max need a number, but this field is {item.describe()}"))
    if rule.never_decreases and item.kind not in ("integer", "float", "computed"):
        problems.append(Problem(at("never_decreases"), text,
                                f"never_decreases needs a number, but this field is {item.describe()}"))
    if rule.minimum is not None and rule.maximum is not None and rule.minimum > rule.maximum:
        problems.append(Problem(at("min"), text, f"min {rule.minimum:g} is greater than max {rule.maximum:g}"))
    if item.kind == "integer" and item.minimum is not None and item.maximum is not None:
        for name, limit in (("min", rule.minimum), ("max", rule.maximum)):
            if limit is not None and not item.minimum <= limit <= item.maximum:
                problems.append(Problem(at(name), text, f"{name} {limit:g} is outside what a "
                                        f"{item.type_name} can hold ({item.minimum} .. {item.maximum})"))
    if item.kind == "enum":
        names = {name.lower() for name, _ in item.enum_values}
        numbers = {value for _, value in item.enum_values}
        for value in rule.expected:
            if value.lower() not in names and not _is_number_in(value, numbers):
                choices = ", ".join(name for name, _ in item.enum_values)
                problems.append(Problem(at("expected"), text, f"{value!r} is not a value of enum "
                                        f"{item.enum_name} ({choices})"))
    if item.kind == "boolean":
        for value in rule.expected:
            if value.lower() not in ("true", "false", "yes", "no", "on", "off", "1", "0"):
                problems.append(Problem(at("expected"), text, f"{value!r} is not true or false"))
    return problems


def _is_number_in(text: str, numbers: set[int]) -> bool:
    try:
        return int(text, 0) in numbers
    except ValueError:
        return False


__all__ = ["CheckResult", "Problem", "check_rules", "configparser", "rules_template"]
