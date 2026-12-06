"""File status lifecycle (STS-01)."""

from __future__ import annotations

from enum import StrEnum


class Status(StrEnum):
    NEW = "new"
    EXTRACTING = "extracting"
    EXTRACTED = "extracted"
    EMBEDDING = "embedding"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


IN_PROGRESS = frozenset({Status.EXTRACTING, Status.EMBEDDING})

_ALLOWED: dict[Status, frozenset[Status]] = {
    Status.NEW: frozenset({Status.EXTRACTING, Status.SKIPPED, Status.FAILED}),
    Status.EXTRACTING: frozenset(
        {Status.EXTRACTED, Status.SKIPPED, Status.FAILED, Status.DONE, Status.EXTRACTING}
    ),
    Status.EXTRACTED: frozenset({Status.EMBEDDING, Status.FAILED, Status.NEW}),
    Status.EMBEDDING: frozenset({Status.EMBEDDING, Status.DONE, Status.FAILED}),
    Status.DONE: frozenset({Status.NEW}),
    Status.FAILED: frozenset({Status.NEW}),
    Status.SKIPPED: frozenset({Status.NEW}),
}


class IllegalTransitionError(ValueError):
    pass


def check_transition(current: str, target: str) -> Status:
    """Return the target status, or raise if the move is not allowed.

    EXTRACTING -> DONE covers a file whose content hash did not change after all.
    EXTRACTING -> EXTRACTING and EMBEDDING -> EMBEDDING cover a resumed workflow.
    """
    cur, tgt = Status(current), Status(target)
    if tgt not in _ALLOWED[cur]:
        raise IllegalTransitionError(f"{cur} -> {tgt}")
    return tgt
