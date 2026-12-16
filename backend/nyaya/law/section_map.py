"""Old <-> new section mapping. SEED DATA: must be verified by the reviewing advocate
against the official comparison tables before use (ticket tracked in GitHub)."""
from __future__ import annotations

# (old_act, old_section) -> (new_act, new_section)
SEED: dict[tuple[str, str], tuple[str, str]] = {
    ("CrPC", "436"): ("BNSS", "478"),
    ("CrPC", "437"): ("BNSS", "480"),
    ("CrPC", "438"): ("BNSS", "482"),
    ("CrPC", "439"): ("BNSS", "483"),
    ("IPC", "34"): ("BNS", "3(5)"),
    ("IPC", "302"): ("BNS", "103"),
    ("IPC", "307"): ("BNS", "109"),
    ("IPC", "376"): ("BNS", "64"),
    ("IPC", "379"): ("BNS", "303"),
    ("IPC", "406"): ("BNS", "316"),
    ("IPC", "420"): ("BNS", "318"),
    ("IPC", "498A"): ("BNS", "85"),
}
_REVERSE = {v: k for k, v in SEED.items()}


def to_new(act: str, section: str) -> tuple[str, str] | None:
    return SEED.get((act, section))


def to_old(act: str, section: str) -> tuple[str, str] | None:
    return _REVERSE.get((act, section))
