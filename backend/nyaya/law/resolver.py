"""Law Version Resolver: deterministic. No LLM, no guessing.

Rules from the advocate review (Dec 2026), see docs/adr/0001-regime-split.md:
- Procedural law (CrPC vs BNSS) follows the FIR registration date.
- Old FIR (before 1 July 2024) keeps CrPC even if the bail hearing is later.
- When the offence and FIR fall on the same side of 1 July 2024, both codes follow that side.
- Offence before 1 July 2024 with FIR on or after it: the advocate's answers conflict
  (one answer says BNS, another says the incident date decides), so we ask the lawyer.
- A missing date is asked for, never inferred.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum

from nyaya.law import section_map as sm

CUTOVER = date(2024, 7, 1)  # on or after => new codes


class Regime(str, Enum):
    OLD = "old"  # IPC / CrPC / Evidence Act
    NEW = "new"  # BNS / BNSS / BSA


@dataclass(frozen=True)
class LegalRegime:
    substantive: Regime | None  # IPC vs BNS
    procedural: Regime | None  # CrPC vs BNSS
    needs_confirmation: tuple[str, ...] = ()  # what the lawyer must supply or decide
    reasons: tuple[str, ...] = ()  # plain-language explanations shown to the lawyer


def regime_for(d: date) -> Regime:
    return Regime.NEW if d >= CUTOVER else Regime.OLD


def resolve(offence_date: date | None, fir_date: date | None) -> LegalRegime:
    needs: list[str] = []
    reasons: list[str] = []

    procedural = regime_for(fir_date) if fir_date else None
    if fir_date is None:
        needs.append("fir_date")
        reasons.append("The FIR registration date is needed to choose CrPC or BNSS.")

    substantive: Regime | None = None
    if offence_date is None:
        needs.append("offence_date")
        reasons.append("The FIR does not state the date of offence. Please enter it.")
    elif fir_date is not None and offence_date > fir_date:
        needs.append("dates_inconsistent")
        reasons.append("The offence date is after the FIR date. Please check both dates.")
    elif fir_date is None or regime_for(offence_date) == regime_for(fir_date):
        substantive = regime_for(offence_date)
    else:
        needs.append("substantive_regime")
        reasons.append(
            "The offence was before 1 July 2024 but the FIR was registered after it. "
            "Please choose whether the offence sections are cited under IPC or BNS."
        )

    return LegalRegime(substantive, procedural, tuple(needs), tuple(reasons))


@dataclass(frozen=True)
class NormalisedSection:
    act: str
    section: str
    as_written: tuple[str, str]
    needs_confirmation: bool
    reason: str = ""


def normalise_sections(
    sections: list[tuple[str, str]], substantive: Regime | None
) -> list[NormalisedSection]:
    """Map FIR sections to the resolved substantive regime. Every change is confirmed by
    the lawyer; unmapped sections are kept and flagged, never dropped."""
    out: list[NormalisedSection] = []
    for act, sec in sections:
        written = (act, sec)
        if act in sm.REGIME_INDEPENDENT_ACTS:
            out.append(NormalisedSection(act, sec, written, False))
        elif substantive is None:
            out.append(NormalisedSection(act, sec, written, True, "Law version not decided yet."))
        elif (substantive is Regime.NEW and act in sm.NEW_ACTS) or (
            substantive is Regime.OLD and act in sm.OLD_ACTS
        ):
            out.append(NormalisedSection(act, sec, written, False))
        else:
            rows = sm.to_new(act, sec) if substantive is Regime.NEW else sm.to_old(act, sec)
            if not rows:
                out.append(NormalisedSection(act, sec, written, True,
                                             f"No mapping found for {act} {sec}."))
            for r in rows:
                new = (r.new_act, r.new_section) if substantive is Regime.NEW else (
                    r.old_act, r.old_section)
                out.append(NormalisedSection(*new, written, True,
                                             f"Converted from {act} {sec}. Please confirm."))
    return out
