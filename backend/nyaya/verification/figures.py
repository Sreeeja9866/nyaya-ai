"""Figures (dates, amounts, ages, numbers) in a draft that appear in none of its sources.

A cheap guard against invented facts: "Rs. 3,50,000" in a ground is fine if the FIR says
"3,50,000"; it is marked for the lawyer if nothing the draft was written from contains it.
Separators are ignored, so 15.06.2024, 15-06-2024 and 15/06/2024 are the same figure, and
2,00,000 matches 200000.
"""
from __future__ import annotations

import re

_FIGURE = re.compile(r"\d[\d,./:-]*\d|\d")


def normalise(text: str) -> str:
    return re.sub(r"[/:-]", ".", text.replace(",", ""))


class FigureIndex:
    """The figures that the sources contain; `unknown` lists the ones a text adds."""

    def __init__(self, *sources: str):
        self._known = normalise(" ".join(sources))

    def unknown(self, text: str, min_digits: int = 1, ignore: set[str] | None = None) -> list[str]:
        out = []
        for f in dict.fromkeys(_FIGURE.findall(text)):
            n = normalise(f).strip(".")
            if sum(c.isdigit() for c in n) < min_digits or (ignore and n in ignore):
                continue
            if n not in self._known:
                out.append(f)
        return out
