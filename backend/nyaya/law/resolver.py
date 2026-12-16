"""Law Version Resolver: deterministic. No LLM, no guessing."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum

CUTOVER = date(2024, 7, 1)  # on or after => new codes


class Regime(str, Enum):
    OLD = "old"  # IPC / CrPC / Evidence Act
    NEW = "new"  # BNS / BNSS / BSA


@dataclass(frozen=True)
class LegalRegime:
    substantive: Regime | None  # IPC vs BNS, by offence date
    procedural: Regime | None  # CrPC vs BNSS, by FIR date
    needs_confirmation: tuple[str, ...] = ()  # fields the lawyer must supply


def regime_for(d: date) -> Regime:
    return Regime.NEW if d >= CUTOVER else Regime.OLD


def resolve(offence_date: date | None, fir_date: date | None) -> LegalRegime:
    """See docs/adr/0001-regime-split.md."""
    missing = []
    if offence_date is None:
        missing.append("offence_date")
    if fir_date is None:
        missing.append("fir_date")
    return LegalRegime(
        substantive=regime_for(offence_date) if offence_date else None,
        procedural=regime_for(fir_date) if fir_date else None,
        needs_confirmation=tuple(missing),
    )
