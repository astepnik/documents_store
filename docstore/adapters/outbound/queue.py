"""ADP-14: enqueue DBOS workflows by name with deterministic IDs (WF-01.1)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from dbos import DBOSClient, EnqueueOptions


class DbosWorkQueue:
    def __init__(self, system_database_url: str) -> None:
        self._client = DBOSClient(system_database_url=system_database_url)

    def enqueue(self, workflow: str, args: Sequence[Any], workflow_id: str, queue: str) -> None:
        options: EnqueueOptions = {
            "workflow_name": workflow,
            "queue_name": queue,
            "workflow_id": workflow_id,
        }
        self._client.enqueue(options, *args)

    def destroy(self) -> None:
        self._client.destroy()
