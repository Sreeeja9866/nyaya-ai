"""Citation verifier, rule layer (#11): fabricated citations never pass unflagged, and the
forms lawyers write are all understood."""
from datetime import date
from itertools import product

import pytest

from nyaya.verification.citations import CaseLaw, extract, problems, verify

NEW = CaseLaw(offences="BNS", procedure="BNSS", offence_date=date(2024, 9, 1))
OLD = CaseLaw(offences="IPC", procedure="CrPC", offence_date=date(2017, 5, 1))


def found(text: str, law: CaseLaw | None = None) -> list[tuple[str, str, str]]:
    return [(c.citation.act, c.citation.section, c.status) for c in verify(text, law)]


@pytest.mark.parametrize("text,expected", [
    ("Section 318(4) of the BNS", [("BNS", "318(4)", "ok")]),
    ("u/s 420 r/w 34 IPC", [("IPC", "420", "ok"), ("IPC", "34", "ok")]),
    ("Sections 318(4), 316(2), r/w 3(5) BNS", [("BNS", "318(4)", "ok"), ("BNS", "316(2)", "ok"),
                                              ("BNS", "3(5)", "ok")]),
    ("Sections 316(2), 318(4), 3(5) BNS", [("BNS", "316(2)", "ok"), ("BNS", "318(4)", "ok"),
                                           ("BNS", "3(5)", "ok")]),
    ("BNS 318(4)", [("BNS", "318(4)", "ok")]),
    ("498-A IPC", [("IPC", "498A", "ok")]),
    ("S. 438 Cr.P.C.", [("CrPC", "438", "ok")]),
    ("Section 41A of the Code of Criminal Procedure, 1973", [("CrPC", "41A", "ok")]),
    ("UNDER SECTION 483 OF THE BHARATIYA NAGARIK SURAKSHA SANHITA, 2023", [("BNSS", "483", "ok")]),
    ("Sections 64(2)(a) BNS", [("BNS", "64(2)(a)", "ok")]),
    ("3, 4 Dowry Prohibition Act, 1961", [("DP Act", "3", "ok"), ("DP Act", "4", "ok")]),
    ("Section 20 NDPS Act", [("NDPS Act", "20", "ok")]),
    ("u/s 3(1)(r) SC/ST (PoA) Act", [("SC/ST Act", "3(1)(r)", "ok")]),
    ("Section 138 of the N.I. Act", [("NI Act", "138", "ok")]),
    ("Section 99 NDPS Act", [("NDPS Act", "99", "not_found")]),
    ("Section 25 of the Arms Act, 1959", [("Arms Act, 1959", "25", "not_checked")]),
    ("Section 4 of the said Act", [("", "4", "unclear")]),
    ("sub-section (3) of section 480", [("", "480", "unclear")]),
])
def test_forms(text, expected):
    assert found(text) == expected


def test_no_false_citations_in_ordinary_text():
    for text in ["The petitioner is aged 35 years and resides at H.No. 4-12, Hill Road.",
                 "Crime No. 123/2024 of Hill Road Police Station registered on 12/03/2024.",
                 "The de facto complainant paid Rs. 4,50,000 on 05-01-2024.",
                 "under the said act the accused is said to have acted."]:
        assert extract(text) == [], text


def test_codes_follow_the_case():
    assert found("u/s 420 IPC", NEW) == [("IPC", "420", "wrong_code")]
    assert found("Section 483 BNSS", OLD) == [("BNSS", "483", "wrong_code")]
    assert found("Section 439 CrPC", OLD) == [("CrPC", "439", "ok")]
    # Offences and procedure are checked separately (offence before July 2024, FIR after).
    mixed = CaseLaw(offences="IPC", procedure="BNSS", offence_date=date(2024, 5, 1))
    assert found("u/s 420 IPC; petition under Section 483 BNSS", mixed) == [
        ("IPC", "420", "ok"), ("BNSS", "483", "ok")]
    # Undecided: no code check at all.
    assert found("u/s 420 IPC and Section 318(4) BNS", CaseLaw()) == [
        ("IPC", "420", "ok"), ("BNS", "318(4)", "ok")]


def test_in_force_date():
    assert found("u/s 376AB IPC", OLD) == [("IPC", "376AB", "not_in_force")]
    later = CaseLaw(offences="IPC", procedure="CrPC", offence_date=date(2019, 1, 1))
    assert found("u/s 376AB IPC", later) == [("IPC", "376AB", "ok")]
    # Offence in June 2024 with the BNS confirmed for the case (advocate rule F1): the code
    # choice is the resolver's, so BNS sections are not flagged as not yet in force.
    june = CaseLaw(offences="BNS", procedure="BNSS", offence_date=date(2024, 6, 15))
    assert found("Section 318(4) BNS", june) == [("BNS", "318(4)", "ok")]


def test_messages_never_say_does_not_exist():
    for c in verify("Section 999 of the BNS, Section 600 BNSS and Section 512 IPC"):
        assert c.status == "not_found"
        assert "not found in our copy" in c.message and "exist" not in c.message


def test_judgments_are_always_flagged():
    checks = verify("In Arnesh Kumar v. State of Bihar, (2014) 8 SCC 273, and AIR 1978 SC 597.")
    assert [c.status for c in checks] == ["judgment"] * 3


def test_ok_checks_carry_the_official_text():
    c = verify("Section 318(4) BNS")[0]
    assert c.heading == "Cheating" and c.text.startswith("(4) Whoever cheats")


# ---------------------------------------------------------------- planted fabrications

TEMPLATES = [
    "It is submitted that the allegations do not attract {c}, as no inducement is alleged.",
    "The petitioner is falsely implicated; even otherwise, {c} is not made out on the FIR.",
    "The offence alleged under {c} is triable by a Magistrate and the petitioner deserves bail.",
    "Bail is the rule and jail the exception; see also {c}.",
    "The police have wrongly added {c}, which has no application to these facts.",
    "THE PETITION UNDER {c} IS MAINTAINABLE BEFORE THIS HON'BLE COURT.",
]
FABRICATED = [
    "Section 999 of the BNS",  # no such section
    "Section 359 BNS",  # one past the last BNS section
    "u/s 532 BNSS",  # one past the last BNSS section
    "Section 512 IPC",  # one past the last IPC section
    "Section 485 Cr.P.C.",  # one past the last CrPC section
    "Section 420 IPC",  # right Act, wrong code for a BNS case
    "Section 439 CrPC",  # wrong code for a BNSS case
    "Section 302A of the Bharatiya Nyaya Sanhita",  # invented lettered section
    "Section 480",  # Act not named
    "Rajesh Kumar v. State of Telangana",  # judgment not in any checked list
    "(2019) 4 SCC 123",  # judgment citation
]


@pytest.mark.parametrize("template,cite", list(product(TEMPLATES, FABRICATED)))
def test_planted_fabrications_are_flagged(template, cite):
    """66 drafts, each with one planted fabricated citation: none passes unflagged."""
    text = template.format(c=cite)
    flagged = problems(verify(text, NEW))
    assert flagged, text
    assert all(c.status != "ok" for c in verify(text, NEW) if c.citation.raw in cite or cite in c.citation.raw)


@pytest.mark.parametrize("template", TEMPLATES)
def test_real_citations_pass(template):
    for cite in ["Section 318(4) of the BNS", "Section 483 of the BNSS", "Sections 115(2), 352 BNS"]:
        text = template.format(c=cite)
        assert problems(verify(text, NEW)) == [], text
