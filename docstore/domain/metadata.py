"""Annotations in documents.meta and the effective-value rule (META-01, META-02)."""

from __future__ import annotations

import copy
from datetime import date
from typing import Any

FIELDS = ("title", "doc_type", "doc_date", "client", "owner")
SOURCE_RANK = ("manual", "file", "path", "regex")

Meta = dict[str, Any]


def entry(
    value: Any, confidence: float, at: str, rule: str | None = None, **extra: Any
) -> dict[str, Any]:
    out: dict[str, Any] = {"value": value, "confidence": confidence, "at": at}
    if rule is not None:
        out["rule"] = rule
    out.update(extra)
    return out


def set_layer(
    meta: Meta, source: str, entries: dict[str, dict[str, Any]], extra: dict[str, Any] | None = None
) -> Meta:
    """Replace one source's entries (META-01.4). Other sources are untouched.

    `entries` maps a field to its entry. Fields of this source that are not in
    `entries` are removed, so a rule that no longer matches stops counting.
    """
    if source == "manual":
        raise ValueError("manual entries are written only by EditAnnotation")
    if source not in SOURCE_RANK:
        raise ValueError(f"unknown source {source}")
    out = copy.deepcopy(meta)
    for field in FIELDS:
        slot = out.get(field, {})
        slot.pop(source, None)
        if field in entries:
            slot[source] = entries[field]
        if slot:
            out[field] = slot
        else:
            out.pop(field, None)
    extras = out.get("extra", {})
    for key in list(extras):
        extras[key].pop(source, None)
        if not extras[key]:
            del extras[key]
    for key, value in (extra or {}).items():
        extras.setdefault(key, {})[source] = value
    if extras:
        out["extra"] = extras
    else:
        out.pop("extra", None)
    return out


def effective(meta: Meta) -> dict[str, Any]:
    """Column values: per field, the entry of the highest-ranked source present."""
    cols: dict[str, Any] = {}
    for field in FIELDS:
        slot = meta.get(field, {})
        value = None
        for source in SOURCE_RANK:
            if source in slot and slot[source].get("value") not in (None, ""):
                value = slot[source]["value"]
                break
        if field == "doc_date" and isinstance(value, str):
            value = _parse_date(value)
        cols[field] = value
    return cols


def _parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None
