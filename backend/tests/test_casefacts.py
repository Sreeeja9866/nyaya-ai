import pytest
from pydantic import ValidationError

from nyaya.models.casefacts import Fact, SourceRef


def test_known_fact_requires_source():
    with pytest.raises(ValidationError):
        Fact[str](value="x")


def test_unknown_fact_has_no_value():
    assert Fact[str].missing().unknown
    with pytest.raises(ValidationError):
        Fact[str](unknown=True, value="x")


def test_valid_fact():
    f = Fact[str](value="x", source=SourceRef(page=1, quote="x"))
    assert f.value == "x"
