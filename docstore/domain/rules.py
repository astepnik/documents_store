"""Path layer (LAY-01) and regex layer (LAY-02). Rules arrive as parsed YAML data."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from docstore.domain.metadata import FIELDS, entry

MONTHS = {
    # Polish genitive and nominative, English full and short names.
    **{
        m: i
        for i, m in enumerate(
            [
                "stycznia",
                "lutego",
                "marca",
                "kwietnia",
                "maja",
                "czerwca",
                "lipca",
                "sierpnia",
                "września",
                "października",
                "listopada",
                "grudnia",
            ],
            1,
        )
    },
    **{
        m: i
        for i, m in enumerate(
            [
                "styczeń",
                "luty",
                "marzec",
                "kwiecień",
                "maj",
                "czerwiec",
                "lipiec",
                "sierpień",
                "wrzesień",
                "październik",
                "listopad",
                "grudzień",
            ],
            1,
        )
    },
    **{
        m: i
        for i, m in enumerate(
            [
                "january",
                "february",
                "march",
                "april",
                "may",
                "june",
                "july",
                "august",
                "september",
                "october",
                "november",
                "december",
            ],
            1,
        )
    },
    **{
        m: i
        for i, m in enumerate(
            ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
        )
    },
}

REGEX_WINDOW = 2000  # LAY-02.1


@dataclass(frozen=True)
class PathRule:
    name: str
    pattern: re.Pattern[str]
    confidence: float


@dataclass(frozen=True)
class DateRule:
    name: str
    pattern: re.Pattern[str]
    confidence: float


@dataclass(frozen=True)
class DocTypeRule:
    doc_type: str
    pattern: re.Pattern[str]
    confidence: float


@dataclass(frozen=True)
class ExtraRule:
    name: str
    field: str
    pattern: re.Pattern[str]
    confidence: float


@dataclass(frozen=True)
class RuleSet:
    path: tuple[PathRule, ...]
    dates: tuple[DateRule, ...]
    doc_types: tuple[DocTypeRule, ...]
    extra: tuple[ExtraRule, ...]


def parse_rules(path_rules: list[dict[str, Any]], regex_rules: dict[str, Any]) -> RuleSet:
    flags = re.IGNORECASE
    return RuleSet(
        path=tuple(
            PathRule(r["name"], re.compile(r["pattern"], flags), float(r.get("confidence", 0.9)))
            for r in path_rules or []
        ),
        dates=tuple(
            DateRule(r["name"], re.compile(r["pattern"], flags), float(r.get("confidence", 0.6)))
            for r in regex_rules.get("dates", [])
        ),
        doc_types=tuple(
            DocTypeRule(
                r["doc_type"],
                re.compile(
                    r"\b(?:" + "|".join(re.escape(k) for k in r["keywords"]) + r")\b", flags
                ),
                float(r.get("confidence", 0.6)),
            )
            for r in regex_rules.get("doc_types", [])
        ),
        extra=tuple(
            ExtraRule(
                r["name"],
                r["field"],
                re.compile(r["pattern"], flags),
                float(r.get("confidence", 0.8)),
            )
            for r in regex_rules.get("extra", [])
        ),
    )


def apply_path_rules(path: str, rules: RuleSet, at: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (field entries, extra entries). The first matching rule wins per field."""
    fields: dict[str, Any] = {}
    extra: dict[str, Any] = {}
    for rule in rules.path:
        m = rule.pattern.search(path)
        if not m:
            continue
        for group, value in m.groupdict().items():
            if not value:
                continue
            if group == "year":
                if "doc_date" not in fields:
                    fields["doc_date"] = entry(
                        f"{value}-01-01", rule.confidence, at, rule.name, precision="year"
                    )
            elif group in FIELDS:
                fields.setdefault(group, entry(value, rule.confidence, at, rule.name))
            else:
                extra.setdefault(group, entry(value, rule.confidence, at, rule.name))
    return fields, extra


def _date_from_match(m: re.Match[str]) -> date | None:
    g = m.groupdict()
    try:
        year = int(g["y"])
        month_raw = g["m"].lower()
        month = int(month_raw) if month_raw.isdigit() else MONTHS[month_raw.rstrip(".")]
        day = int(g.get("d") or 1)
        return date(year, month, day)
    except (KeyError, ValueError, TypeError):
        return None


def apply_regex_rules(text: str, rules: RuleSet, at: str) -> tuple[dict[str, Any], dict[str, Any]]:
    window = text[:REGEX_WINDOW]
    fields: dict[str, Any] = {}
    extra: dict[str, Any] = {}

    best: tuple[int, date, DateRule] | None = None
    for drule in rules.dates:
        for m in drule.pattern.finditer(window):
            found = _date_from_match(m)
            if found and 1900 <= found.year <= 2100 and (best is None or m.start() < best[0]):
                best = (m.start(), found, drule)
                break
    if best:
        fields["doc_date"] = entry(best[1].isoformat(), best[2].confidence, at, best[2].name)

    for trule in rules.doc_types:
        if trule.pattern.search(window):
            fields["doc_type"] = entry(trule.doc_type, trule.confidence, at, "doc_type")
            break

    for erule in rules.extra:
        found_id = erule.pattern.search(window)
        if found_id and erule.field not in extra:
            value = found_id.groupdict().get("value") or found_id.group(0)
            extra[erule.field] = entry(value.strip(), erule.confidence, at, erule.name)
    return fields, extra
