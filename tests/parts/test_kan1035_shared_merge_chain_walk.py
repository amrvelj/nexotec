"""KAN-1035: Parts' `contact.merged` consumer walks the merge chain with the shared
`app/core/merge_chain.py::locked_end_of_chain` (ADR-296) and keeps no copy of the walk. Its own
part is the lock: the pair {duplicate, end} sorted, under a savepoint given back when the end
moved. The races themselves are `test_kan963_supplier_races.py` (Postgres)."""

import uuid

from app.core import merge_chain
from app.parts import consumers


def test_the_consumer_walks_with_the_shared_function_and_locks_the_pair_afresh_when_the_end_moved(
    db_session, monkeypatch
):
    group_id, duplicate, survivor, later = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    # The survivor reads live first; under its lock it has been merged on into `later`.
    ends = iter([None, later, later])
    monkeypatch.setattr(consumers, "resolve_live_contact_id", lambda _db, **_kw: next(ends))
    pairs: list[frozenset[uuid.UUID]] = []
    monkeypatch.setattr(consumers, "lock_supplier_contacts", lambda _db, ids: pairs.append(frozenset(ids)))
    walks: list[uuid.UUID] = []
    real_walk = merge_chain.locked_end_of_chain

    def _spy(start_id, **kwargs):
        walks.append(start_id)
        assert kwargs.get("release") is not None, "Parts locks a sorted pair and must give it back"
        return real_walk(start_id, **kwargs)

    monkeypatch.setattr(consumers, "locked_end_of_chain", _spy)

    target = consumers._lock_duplicate_and_end_of_the_chain(
        db_session, group_id=group_id, duplicate_id=duplicate, survivor_id=survivor
    )

    assert target == later
    assert walks == [survivor]
    assert pairs == [frozenset({duplicate, survivor}), frozenset({duplicate, later})]
    assert not db_session.in_nested_transaction(), "no savepoint is left open"


def test_parts_keeps_no_walk_of_its_own():
    source = consumers.__loader__.get_source(consumers.__name__)  # type: ignore[union-attr]
    assert "while True" not in source
    assert "_locked_end_of_the_chain" not in source
