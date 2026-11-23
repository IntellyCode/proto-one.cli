from multiprocessing import shared_memory

import numpy as np

LINE = 64
HEADER = 2 * LINE


class SampleRing:
    """A single-producer single-consumer ring of items of one numpy dtype in shared memory.

    The segment holds a header, the write position and the read position on separate 64-byte
    lines, followed by `capacity` items. Positions count items since creation. One process
    calls `write` and another calls `read` or `read_into`; neither takes a lock. `create` makes
    and owns a segment (the owner calls `unlink` to remove it), `attach` maps an existing one by
    name.
    """

    def __init__(
        self,
        memory: shared_memory.SharedMemory,
        capacity: int,
        dtype: np.dtype | type | list,
    ):
        self._memory: shared_memory.SharedMemory | None = memory
        self._capacity = capacity
        self._positions: np.ndarray | None = np.ndarray(
            (2 * LINE // 8,), np.int64, buffer=memory.buf
        )
        self._items: np.ndarray | None = np.ndarray(
            (capacity,), np.dtype(dtype), buffer=memory.buf, offset=HEADER
        )

    @classmethod
    def create(cls, capacity: int, dtype: np.dtype | type | list) -> "SampleRing":
        """Creates and owns a segment of `capacity` items."""
        size = HEADER + capacity * np.dtype(dtype).itemsize
        memory = shared_memory.SharedMemory(create=True, size=size)
        memory.buf[:HEADER] = bytes(HEADER)
        return cls(memory, capacity, dtype)

    @classmethod
    def attach(cls, name: str, capacity: int, dtype: np.dtype | type | list) -> "SampleRing":
        """Maps the segment `name` made by `create`."""
        return cls(shared_memory.SharedMemory(name=name, track=False), capacity, dtype)

    @property
    def name(self) -> str:
        """The segment's name."""
        return self._memory.name

    @property
    def written(self) -> int:
        """Items written since creation."""
        return int(self._positions[0])

    @property
    def consumed(self) -> int:
        """Items read since creation."""
        return int(self._positions[LINE // 8])

    def available(self) -> int:
        """Returns the items written and not yet read."""
        return self.written - self.consumed

    def free(self) -> int:
        """Returns the items `write` accepts."""
        return self._capacity - self.available()

    def write(self, items: np.ndarray) -> int:
        """Copies as many of `items` as fit and returns that count."""
        count = min(len(items), self.free())
        start = self.written % self._capacity
        head = min(count, self._capacity - start)
        self._items[start : start + head] = items[:head]
        self._items[: count - head] = items[head:count]
        self._positions[0] += count
        return count

    def read(self, count: int) -> np.ndarray:
        """Returns a copy of up to `count` available items."""
        out = np.empty(min(count, self.available()), self._items.dtype)
        self.read_into(out)
        return out

    def read_into(self, out: np.ndarray) -> int:
        """Fills the front of `out` with available items and returns the count."""
        count = min(len(out), self.available())
        start = self.consumed % self._capacity
        head = min(count, self._capacity - start)
        out[:head] = self._items[start : start + head]
        out[head:count] = self._items[: count - head]
        self._positions[LINE // 8] += count
        return count

    def close(self) -> None:
        """Unmaps the segment."""
        self._positions = self._items = None
        memory, self._memory = self._memory, None
        memory.close()

    def unlink(self) -> None:
        """Removes the segment; the creating process calls this before `close`."""
        self._memory.unlink()
