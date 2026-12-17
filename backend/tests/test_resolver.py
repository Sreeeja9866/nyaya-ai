from datetime import date

from nyaya.law.resolver import Regime, normalise_sections, resolve

JUNE, AUG = date(2024, 6, 15), date(2024, 8, 1)


def test_both_before_cutover_is_old():
    r = resolve(date(2024, 6, 1), date(2024, 6, 30))
    assert (r.substantive, r.procedural, r.needs_confirmation) == (Regime.OLD, Regime.OLD, ())


def test_cutover_day_is_new():
    r = resolve(date(2024, 7, 1), date(2024, 7, 1))
    assert (r.substantive, r.procedural) == (Regime.NEW, Regime.NEW)


def test_old_fir_keeps_crpc_even_if_hearing_later():
    assert resolve(date(2024, 5, 1), date(2024, 6, 1)).procedural is Regime.OLD


def test_offence_before_fir_after_asks_lawyer():
    r = resolve(JUNE, AUG)
    assert r.procedural is Regime.NEW
    assert r.substantive is None
    assert r.needs_confirmation == ("substantive_regime",)


def test_missing_offence_date_asks():
    r = resolve(None, AUG)
    assert r.procedural is Regime.NEW and r.substantive is None
    assert r.needs_confirmation == ("offence_date",)


def test_missing_fir_date_asks():
    r = resolve(JUNE, None)
    assert r.procedural is None and r.substantive is Regime.OLD
    assert r.needs_confirmation == ("fir_date",)


def test_both_missing():
    assert resolve(None, None).needs_confirmation == ("fir_date", "offence_date")


def test_offence_after_fir_is_flagged():
    assert resolve(AUG, JUNE).needs_confirmation == ("dates_inconsistent",)


def test_ipc_sections_in_new_case_are_converted_and_confirmed():
    out = normalise_sections([("IPC", "420"), ("IPC", "34")], Regime.NEW)
    assert [(s.act, s.section) for s in out] == [("BNS", "318"), ("BNS", "3(5)")]
    assert all(s.needs_confirmation for s in out)


def test_matching_sections_pass_through():
    out = normalise_sections([("BNS", "318")], Regime.NEW)
    assert out[0].needs_confirmation is False


def test_special_statutes_untouched():
    out = normalise_sections([("NDPS Act", "20(b)(ii)(B)")], Regime.NEW)
    assert (out[0].act, out[0].needs_confirmation) == ("NDPS Act", False)


def test_unmapped_kept_and_flagged():
    out = normalise_sections([("IPC", "999")], Regime.NEW)
    assert (out[0].act, out[0].section, out[0].needs_confirmation) == ("IPC", "999", True)


def test_undecided_regime_flags_everything():
    out = normalise_sections([("IPC", "420")], None)
    assert out[0].act == "IPC" and out[0].needs_confirmation


def test_new_to_old_one_to_many():
    out = normalise_sections([("BNS", "316")], Regime.OLD)
    assert {s.section for s in out} == {"406", "409"}
