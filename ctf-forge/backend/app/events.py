"""In-process fan-out of session events to every open browser tab."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

Event = dict[str, Any]


class Hub:
    def __init__(self) -> None:
        self._queues: dict[str, set[asyncio.Queue[Event | None]]] = defaultdict(set)

    @contextmanager
    def subscribe(self, sid: str) -> Iterator[asyncio.Queue[Event | None]]:
        queue: asyncio.Queue[Event | None] = asyncio.Queue(maxsize=2000)
        self._queues[sid].add(queue)
        try:
            yield queue
        finally:
            self._queues[sid].discard(queue)
            if not self._queues[sid]:
                del self._queues[sid]

    async def publish(self, sid: str, event: Event) -> None:
        for queue in list(self._queues.get(sid, ())):
            if queue.full():  # a stuck tab: drop it, it reloads the state when it reconnects
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(None)
            else:
                queue.put_nowait(event)
