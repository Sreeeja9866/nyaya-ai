"""Law Version Resolver: deterministic. No LLM, no guessing.

Rules from the advocate review (Dec 2026), see docs/adr/0001-regime-split.md:
- Procedural law (CrPC vs BNSS) follows the FIR registration date.
- Old FIR (before 1 July 2024) keeps CrPC even if the bail hearing is later.
- When the offence and FIR fall on the same side of 1 July 2024, both codes follow that side.
- Offence before 1 July 2024 with FIR on or after it: ask the lawyer. If the FIR itself
  cites BNS offences, BNS is pre-selected (round 2, F1); the lawyer still confirms.
- Offence continuing across 1 July 2024: the FIR date decides (round 2, F2).
- Anticipatory bail before an FIR (only if the lawyer opts in, F3): no FIR date exists,
  and any FIR registered now would be under BNSS, so procedural is BNSS.
- A missing date is asked for, never inferred.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import TYPE_CHECKING

from nyaya.law import section_map as sm

if TYPE_CHECKING:
    from nyaya.models.casefacts import CaseFacts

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
    # Pre-selected answer when substantive needs the lawyer's choice. Never applied unasked.
    suggested_substantive: Regime | None = None


def regime_for(d: date) -> Regime:
    return Regime.NEW if d >= CUTOVER else Regime.OLD


def resolve(
    offence_date: date | None,
    fir_date: date | None,
    *,
    offence_end_date: date | None = None,
    fir_acts: Iterable[str] = (),
    pre_fir: bool = False,
) -> LegalRegime:
    needs: list[str] = []
    reasons: list[str] = []

    if fir_date is not None:
        fir_regime: Regime | None = regime_for(fir_date)
    elif pre_fir:
        fir_regime = Regime.NEW
        reasons.append("No FIR yet. Anticipatory bail before an FIR is filed under BNSS.")
    else:
        fir_regime = None
        needs.append("fir_date")
        reasons.append("The FIR registration date is needed to choose CrPC or BNSS.")
    procedural = fir_regime

    substantive: Regime | None = None
    suggested: Regime | None = None
    continuing = offence_end_date is not None and offence_date is not None and (
        regime_for(offence_date) != regime_for(offence_end_date)
    )
    if offence_date is None:
        needs.append("offence_date")
        reasons.append("The FIR does not state the date of offence. Please enter it.")
    elif (fir_date is not None and offence_date > fir_date) or (
        offence_end_date is not None and offence_end_date < offence_date
    ):
        needs.append("dates_inconsistent")
        reasons.append("The offence and FIR dates do not fit together. Please check them.")
    elif continuing:
        substantive = fir_regime  # None if the FIR date is still missing; already asked
        if fir_regime is not None:
            reasons.append("The offence continued past 1 July 2024, so the FIR date decides.")
    elif fir_regime is None or regime_for(offence_date) == fir_regime:
        substantive = regime_for(offence_date)
    else:
        needs.append("substantive_regime")
        acts = set(fir_acts)
        if "BNS" in acts and "IPC" not in acts:
            suggested = Regime.NEW
            reasons.append(
                "The offence was before 1 July 2024 but the FIR was registered after it. "
                "The FIR cites BNS offences, so BNS is pre-selected. Please confirm."
            )
        else:
            reasons.append(
                "The offence was before 1 July 2024 but the FIR was registered after it. "
                "Please choose whether the offence sections are cited under IPC or BNS."
            )

    return LegalRegime(substantive, procedural, tuple(needs), tuple(reasons), suggested)


def resolve_facts(facts: CaseFacts) -> LegalRegime:
    """Resolve from extracted or lawyer-confirmed facts. Re-run after every fact edit."""
    end = facts.offence_end_date
    return resolve(
        facts.offence_date.value,
        None if facts.pre_fir else facts.fir_date.value,
        offence_end_date=end.value if end is not None else None,
        fir_acts=[s.act for s in facts.offence_sections],
        pre_fir=facts.pre_fir,
    )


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
        if not act:
            out.append(NormalisedSection(act, sec, written, True,
                                         "The FIR does not say which act this section is from."))
        elif act not in sm.OLD_ACTS | sm.NEW_ACTS:
            # Only IPC/CrPC/IEA were replaced in 2024; every other act is kept as written.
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
