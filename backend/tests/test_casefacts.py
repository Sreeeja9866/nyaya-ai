from datetime import date

import pytest
from pydantic import ValidationError

from nyaya.law.resolver import Regime, resolve_facts
from nyaya.models.casefacts import CaseFacts, Fact, OffenceSection, SourceRef

SRC = SourceRef(page=1, quote="synthetic")


def known(v):
    return Fact(value=v, source=SRC)


def make(**over) -> CaseFacts:
    base = {
        "petition_type": "anticipatory",
        "fir_number": known("12/2024"),
        "police_station": known("Synthetic PS"),
        "fir_date": known(date(2024, 8, 1)),
        "offence_date": known(date(2024, 6, 15)),
        "complainant": known("X"),
        "offence_sections": [OffenceSection(act="BNS", section="318", source=SRC)],
        "allegations": known("synthetic allegations"),
        "custody_status": known("not_arrested"),
    }
    base.update(over)
    return CaseFacts(**base)


def test_pre_fir_only_for_anticipatory():
    with pytest.raises(ValidationError):
        make(petition_type="regular", pre_fir=True)


def test_pre_fir_does_not_ask_for_fir_fields():
    m = Fact.missing()
    f = make(pre_fir=True, fir_number=m, police_station=m, fir_date=m)
    assert f.unknown_fields() == []


def test_resolve_facts_preselects_bns_from_fir_sections():
    r = resolve_facts(make())
    assert r.suggested_substantive is Regime.NEW and r.substantive is None


def test_resolve_facts_continuing_offence():
    r = resolve_facts(make(offence_end_date=known(date(2024, 7, 20))))
    assert r.substantive is Regime.NEW and r.needs_confirmation == ()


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
