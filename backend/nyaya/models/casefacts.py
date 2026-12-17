"""CaseFacts: validated extraction output. Every field is sourced or explicitly unknown."""
from __future__ import annotations

from datetime import date
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, Field, model_validator

T = TypeVar("T")


class SourceRef(BaseModel):
    page: int = Field(ge=1)
    quote: str = Field(min_length=1)


class Fact(BaseModel, Generic[T]):
    """A value with provenance, or unknown. Never both, never neither."""

    value: T | None = None
    unknown: bool = False
    source: SourceRef | None = None
    low_confidence: bool = False

    @model_validator(mode="after")
    def _check(self) -> Fact[T]:
        if self.unknown:
            if self.value is not None or self.source is not None:
                raise ValueError("unknown fact cannot carry a value or source")
        else:
            if self.value is None:
                raise ValueError("fact needs a value or unknown=True")
            if self.source is None:
                raise ValueError("known fact needs a source reference")
        return self

    @classmethod
    def missing(cls) -> Fact[T]:
        return cls(unknown=True)


class OffenceSection(BaseModel):
    act: str  # as written in FIR, e.g. "IPC"
    section: str  # e.g. "420", "498A"
    source: SourceRef


FIR_FIELDS = frozenset({"fir_number", "police_station", "fir_date"})


class CaseFacts(BaseModel):
    petition_type: Literal["regular", "anticipatory"]
    # Anticipatory bail before any FIR exists. Off unless the lawyer opts in (advocate F3).
    pre_fir: bool = False
    fir_number: Fact[str]
    police_station: Fact[str]
    fir_date: Fact[date]
    offence_date: Fact[date]  # date the offence began
    # Only for an offence that continued over a period; None means a single date.
    offence_end_date: Fact[date] | None = None
    accused: list[Fact[str]] = []
    complainant: Fact[str]
    offence_sections: list[OffenceSection] = []
    allegations: Fact[str]
    custody_status: Fact[Literal["in_custody", "not_arrested", "on_interim_protection"]]
    chronology: list[Fact[str]] = []

    @model_validator(mode="after")
    def _pre_fir_only_for_anticipatory(self) -> CaseFacts:
        if self.pre_fir and self.petition_type != "anticipatory":
            raise ValueError("pre_fir is only allowed for anticipatory bail")
        return self

    def unknown_fields(self) -> list[str]:
        """Names of scalar fields the lawyer must fill at checkpoint 1."""
        return [
            n
            for n, v in self
            if isinstance(v, Fact)
            and (v.unknown or v.low_confidence)
            and not (self.pre_fir and n in FIR_FIELDS)
        ]
