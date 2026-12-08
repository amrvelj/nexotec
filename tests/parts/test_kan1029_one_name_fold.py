"""KAN-1029: Parts compares a name on the one fold every list uses,
`app/core/text_fold.py::fold_name` (KAN-985), and keeps no copy of its own — two copies of one
rule drift (a change to what «ignoring case» means would reach one list and not the other).

The keys Parts stores are the core fold of the name, so nothing stored changes (no data
migration); the guard that no other module defines a `fold_name` is
`tests/architecture/test_one_name_fold.py`."""

import pytest

from app.core import text_fold
from app.parts.models import master_data
from app.parts.models.article import Article
from app.parts.models.master_data import ArticleGroup, PartsReasonKind, Reason, Unit

_NAMES = ["Stück", "Stück", "STRAẞE", "  Öl   und  Fett ", "Liter"]


@pytest.mark.parametrize("name", _NAMES)
def test_a_list_entrys_key_is_the_core_fold_of_its_name(name):
    for entry in (Unit(name=name), ArticleGroup(name=name), Reason(name=name, kind=PartsReasonKind.RETURN)):
        assert entry.name_key == text_fold.fold_name(name), type(entry).__name__


@pytest.mark.parametrize("name", _NAMES)
def test_an_articles_manufacturer_key_is_the_core_fold_of_its_manufacturer(name):
    assert Article(manufacturer=name).manufacturer_key == text_fold.fold_name(name)


def test_parts_uses_the_core_fold_and_keeps_none_of_its_own():
    assert master_data.fold_name is text_fold.fold_name
