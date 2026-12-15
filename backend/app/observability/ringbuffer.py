"""A small thread-safe, fixed-capacity ring buffer.

Every item gets a monotonically increasing sequence number so clients can
tail the buffer ("give me everything after seq N") or page backwards
("the 100 items before seq N") without missing or repeating entries.
Memory is bounded by ``capacity``; the oldest items fall off the end.
"""
import threading
from collections import deque
from typing import Any, Callable, Iterable, List, Optional


class RingBuffer:
    def __init__(self, capacity: int):
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = capacity
        self._items: deque = deque(maxlen=capacity)
        self._lock = threading.Lock()
        self._seq = 0

    def append(self, item: dict) -> int:
        """Store ``item`` (a dict) and return its sequence number. The dict is
        annotated in place with a ``seq`` key."""
        with self._lock:
            self._seq += 1
            item["seq"] = self._seq
            self._items.append(item)
            return self._seq

    def __len__(self) -> int:
        return len(self._items)

    @property
    def last_seq(self) -> int:
        return self._seq

    def snapshot(self) -> List[dict]:
        with self._lock:
            return list(self._items)

    def query(
        self,
        predicate: Optional[Callable[[dict], bool]] = None,
        after: Optional[int] = None,
        before: Optional[int] = None,
        limit: int = 100,
        newest_first: bool = True,
    ) -> List[dict]:
        """Filter the buffer.

        - ``after``: only items with seq > after (live tail); returns the
          *oldest* matches first so a tailing client never skips any.
        - ``before``: only items with seq < before (paging back in time).
        - otherwise: the newest ``limit`` matches.
        """
        items: Iterable[Any] = self.snapshot()
        if after is not None:
            out = []
            for it in items:
                if it["seq"] > after and (predicate is None or predicate(it)):
                    out.append(it)
                    if len(out) >= limit:
                        break
            return out

        out = []
        for it in reversed(list(items)):
            if before is not None and it["seq"] >= before:
                continue
            if predicate is None or predicate(it):
                out.append(it)
                if len(out) >= limit:
                    break
        return out if newest_first else list(reversed(out))

    def find(self, predicate: Callable[[dict], bool]) -> Optional[dict]:
        for it in reversed(self.snapshot()):
            if predicate(it):
                return it
        return None

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
