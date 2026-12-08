"""KAN-1035: `locked_end_of_chain` takes a `release` for a caller that locks in an order of its
own (Parts: the supplier contacts, sorted). An end that moved while it was being locked is
given back before the next is locked; without `release` every lock is kept, down the chain
(KAN-1001's behaviour, unchanged)."""

import uuid

from app.core.merge_chain import locked_end_of_chain


def test_a_moved_end_is_given_back_before_the_next_is_locked():
    a, b, c, d = (uuid.uuid4() for _ in range(4))
    ends = iter([b, c, d, d])  # B read first; under B's lock C; under C's lock D; under D's lock D
    held: list[uuid.UUID] = []
    log: list[tuple[str, uuid.UUID]] = []

    def _lock(end_id: uuid.UUID) -> None:
        held.append(end_id)
        log.append(("lock", end_id))

    def _release(end_id: uuid.UUID) -> None:
        held.remove(end_id)
        log.append(("release", end_id))

    end = locked_end_of_chain(a, resolve_end=lambda _start: next(ends), lock=_lock, release=_release)

    assert end == d
    assert held == [d], "only the end's lock is held at the end"
    assert log == [("lock", b), ("release", b), ("lock", c), ("release", c), ("lock", d)]


def test_an_end_that_does_not_move_is_never_released():
    a, b = uuid.uuid4(), uuid.uuid4()
    released: list[uuid.UUID] = []

    end = locked_end_of_chain(a, resolve_end=lambda _start: b, lock=lambda _end: None, release=released.append)

    assert end == b and released == []
