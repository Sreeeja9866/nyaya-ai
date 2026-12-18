"""Statute knowledge base (#9): the packaged file is complete and lookups are exact."""
import gzip
import json
from importlib.resources import files

import pytest

from nyaya.kb import build, store


def _rows():
    raw = files("nyaya.kb").joinpath("data/statutes.jsonl.gz").read_bytes()
    return [json.loads(x) for x in gzip.decompress(raw).decode("utf-8").splitlines()]


def test_every_act_complete():
    meta = store.sources()["acts"]
    for act, last in build.EXPECTED_LAST.items():
        assert meta[act]["last"] == last
        assert meta[act]["missing"] == [], act
        assert meta[act]["with_heading"] == meta[act]["sections"], act
    assert {a: meta[a]["sections"] for a in meta} == {
        "BNS": 358, "BNSS": 531, "IPC": 572, "CrPC": 532, "DP Act": 13, "NDPS Act": 127,
        "POCSO Act": 47, "SC/ST Act": 26, "IT Act": 123, "NI Act": 155}
    assert meta["NDPS Act"]["as_on"]  # India Code copies say how current they are


def test_text_is_clean():
    for r in _rows():
        assert "�" not in r["text"] + r["heading"], (r["act"], r["section"])
        assert r["text"].startswith(r["section"] + "."), (r["act"], r["section"])
        assert "subsection" not in r["text"]  # "sub-\nsection" kept its hyphen
        assert "CHAPTER" not in r["text"], (r["act"], r["section"])


@pytest.mark.parametrize("act,sec,heading", [
    ("BNSS", "480", "When bail may be taken in case of non-bailable offence"),
    ("BNSS", "482", "Direction for grant of bail to person apprehending arrest"),
    ("BNSS", "483", "Special powers of High Court or Court of Session regarding bail"),
    ("CrPC", "437", "When bail may be taken in case of non-bailable offence"),
    ("CrPC", "438", "Direction for grant of bail to person apprehending arrest"),
    ("CrPC", "41A", "Notice of appearance before police officer"),
    ("CrPC", "436A", "Maximum period for which an undertrial prisoner can be detained"),
    ("BNS", "103", "Punishment for murder"),
    ("BNS", "318", "Cheating"),
    ("IPC", "498A", "Husband or relative of husband of a woman subjecting her to cruelty"),
    ("IPC", "304B", "Dowry death"),
    ("IPC", "10", "“Man”. “Woman”"),
    ("BNSS", "279", "Non-appearance or death of complainant"),  # repaired heading
    ("DP Act", "3", "Penalty for giving or taking dowry"),
    ("NDPS Act", "37", "Offences to be cognizable and non-bailable"),
    ("POCSO Act", "4", "Punishment for penetrative sexual assault"),
    ("SC/ST Act", "18", ("Section 438 of the Code not to apply to persons committing an offence "
                         "under the Act")),
    ("SC/ST Act", "18A", "No enquiry or approval required"),
    ("IT Act", "66", "Computer related offences"),
    ("NI Act", "138", "Dishonour of cheque for insufficiency, etc., of funds in the account"),
    ("NI Act", "148", ("Power of Appellate Court to order payment pending appeal against "
                       "conviction")),
])
def test_headings(act, sec, heading):
    assert store.section(act, sec).heading == heading


def test_sub_section_text():
    p = store.section("BNS", "318(4)")
    assert p.text.startswith("(4) Whoever cheats and thereby dishonestly induces")
    assert "seven years" in p.text and "(5)" not in p.text
    assert p.section_text.startswith("318. (1)")
    assert p.cite == "Section 318(4), BNS"
    # Amended sub-sections are bracketed in the India Code copy.
    p = store.section("CrPC", "437(1)")
    assert p.text.startswith("437. [(1) When any person") and "(2)" not in p.text[:60]
    assert len(p.text) < len(p.section_text)
    # An unknown sub-section falls back to the whole section.
    assert store.section("BNS", "318(9)").text == store.section("BNS", "318").text


def test_not_in_our_copy():
    assert store.section("BNS", "999") is None
    assert store.section("Arms Act", "25") is None  # Acts not in the knowledge base
    assert store.section("NDPS Act", "99") is None
    assert not store.exists("IPC", "512")
    assert store.exists("Cr.P.C.", "41A")


@pytest.mark.parametrize("written,name", [
    ("BNS", "BNS"), ("bnss", "BNSS"), ("Cr.P.C.", "CrPC"), ("CrPC", "CrPC"),
    ("IPC, 1860", "IPC"), ("Indian Penal Code", "IPC"),
    ("Code of Criminal Procedure, 1973", "CrPC"), ("Arms Act", None),
    ("NDPS Act", "NDPS Act"), ("D.P. Act", "DP Act"), ("Dowry Prohibition Act, 1961", "DP Act"),
    ("SC/ST (PoA) Act", "SC/ST Act"), ("N.I. Act", "NI Act"), ("POCSO Act", "POCSO Act"),
    ("Scheduled Castes and the Scheduled Tribes (Prevention of Atrocities) Act, 1989", "SC/ST Act"),
])
def test_act_names(written, name):
    assert store.act_name(written) == name


def test_split_section():
    assert store.split_section("318(4)") == ("318", ["4"])
    assert store.split_section("64 (2)(a)") == ("64", ["2", "a"])
    assert store.split_section("498a") == ("498A", [])


def test_ipc_2018_amendment():
    p = store.section("IPC", "376AB")
    assert "under twelve years" in p.text and "2018" in p.source
    for sec in ("376DA", "376DB"):
        assert store.exists("IPC", sec)
    assert "ten years" in store.section("IPC", "376").note
    order = store.sections("IPC")
    assert order.index("376A") < order.index("376AB") < order.index("376B")
    assert order.index("376D") < order.index("376DA") < order.index("376DB") < order.index("376E")


def test_repealed_rows_are_marked():
    for sec in ("161", "165A", "56"):
        p = store.section("IPC", sec)
        assert "Rep" in p.text, sec
    # Omitted, with a footnote digit printed against the number ("266A.").
    p = store.section("IT Act", "66A")
    assert "Omitted" in p.text and "offensive messages" in p.heading
    assert "66A" not in store.section("IT Act", "66").text


def test_state_amendments_kept_apart():
    p = store.section("CrPC", "438")
    assert "West Bengal" in p.state_amendments
    assert "West Bengal" not in p.section_text
    assert store.section("BNSS", "482").state_amendments == ""


def test_search():
    assert [p.section for p in store.search("dowry death")][:2] == ["80", "304B"]
    assert "318" in [p.section for p in store.search("cheating", act="BNS", limit=3)]
    assert store.search("undertrial detained", act="CrPC")[0].section == "436A"
    assert "35" in [p.section for p in store.search("arrest without warrant", act="BNSS", limit=3)]
    assert store.search("") == [] and store.search("bail", act="NDPS") == []
    # FTS syntax in the query is ignored, not executed.
    assert isinstance(store.search('bail" OR NEAR(x'), list)


def test_section_map_matches_official_text():
    """Every IPC/CrPC/BNS/BNSS section in the correspondence map is in the official text,
    and every sub-section it names can be found inside its section."""
    from nyaya.law import section_map as sm
    for r in sm.rows():
        for act, sec in ((r.old_act, r.old_section), (r.new_act, r.new_section)):
            if not store.act_name(act):
                continue
            p = store.section(act, sec)
            assert p, (act, sec)
            if "(" in sec:
                assert p.text != p.section_text, (act, sec)


def test_paragraphs():
    assert build._paragraphs("sub-\nsection (1) and con-\ntinued") == "sub-section (1) and continued"
    assert build._paragraphs("text\n(a) clause\nProvided that") == "text\n(a) clause\nProvided that"
    assert build._paragraphs("483.(1) A\n(a)that") == "483. (1) A\n(a) that"
