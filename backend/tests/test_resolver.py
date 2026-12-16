from datetime import date

from nyaya.law.resolver import Regime, resolve


def test_before_cutover_is_old():
    r = resolve(date(2024, 6, 30), date(2024, 6, 30))
    assert (r.substantive, r.procedural) == (Regime.OLD, Regime.OLD)


def test_cutover_day_is_new():
    r = resolve(date(2024, 7, 1), date(2024, 7, 1))
    assert (r.substantive, r.procedural) == (Regime.NEW, Regime.NEW)


def test_offence_june_fir_august_splits_regimes():
    r = resolve(date(2024, 6, 15), date(2024, 8, 1))
    assert (r.substantive, r.procedural) == (Regime.OLD, Regime.NEW)


def test_missing_dates_ask_not_guess():
    r = resolve(None, date(2025, 1, 1))
    assert r.substantive is None and r.needs_confirmation == ("offence_date",)
    r = resolve(None, None)
    assert r.needs_confirmation == ("offence_date", "fir_date")
