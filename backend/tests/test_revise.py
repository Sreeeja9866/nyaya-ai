"""Follow-up edits in chat (#20): rules around what the AI proposes."""
from fastapi.testclient import TestClient

from nyaya.analysis.case import analyse_case
from nyaya.analysis.order import OrderReading, OrderReason, read_order
from nyaya.api.app import app, get_llm
from nyaya.devtools.sample_analysis import CANNED, CANNED_BODY
from nyaya.devtools.sample_documents import SAMPLE_ORDER
from nyaya.devtools.sample_fir import sample_fir_pdf
from nyaya.drafting.petition import Choices, check_citations, draft_petition
from nyaya.drafting.revise import (
    FOLLOW_UPS,
    SYSTEM,
    Change,
    RevisionPlan,
    build_prompt,
    follow_ups,
    revise_draft,
)
from nyaya.ingestion.cctns import field_date, parse_cctns
from nyaya.ingestion.documents import from_text
from nyaya.ingestion.pdf import ingest
from nyaya.llm.fake import FakeLLM
from nyaya.verification.citations import CaseLaw

DOC = ingest(sample_fir_pdf())
FIR = parse_cctns(DOC)
ANALYSIS = analyse_case(DOC, FIR, FakeLLM(CANNED))
CHOICES = Choices(clients=[1], custody="in_custody", earlier_application="none")
DRAFT = draft_petition(DOC, FIR, ANALYSIS, CHOICES, "BNSS", FakeLLM(CANNED_BODY),
                       offences="BNS")


def idx(draft, start: str) -> int:
    return next(i for i, p in enumerate(draft.paragraphs) if p.text.startswith(start))


def run(*changes: Change, question: str = "", reply: str = "Done.", draft=DRAFT,
        request: str = "please revise"):
    plan = RevisionPlan(question=question, changes=list(changes), reply=reply)
    return revise_draft(DOC, FIR, draft, request, FakeLLM(plan), offences="BNS",
                        procedure="BNSS")


def numbered(draft) -> list[str]:
    return [p.text for p in draft.paragraphs if p.text[:1].isdigit()]


def test_missing_fact_asks_and_changes_nothing():
    r = run(Change(action="replace", paragraph=idx(DRAFT, "2."), text="He is 30 years old."),
            question="How old is the petitioner?")
    assert r.asked and r.draft is None and r.reply == "How old is the petitioner?"


def test_replace_keeps_number_and_checks_the_new_quote():
    r = run(Change(action="replace", paragraph=idx(DRAFT, "2."),
                   text="The dispute is purely commercial; the complainant paid an advance.",
                   quote="paid Rs. 2,00,000/- in cash as advance"))
    d = r.draft
    assert d.paragraphs[idx(DRAFT, "2.")].text == (
        "2. The dispute is purely commercial; the complainant paid an advance.")
    assert {s.number: s.evidence.found for s in d.ground_sources} == {2: True, 4: False}
    assert len(d.paragraphs) == len(DRAFT.paragraphs)


def test_insert_renumbers_and_moves_ground_sources():
    r = run(Change(action="insert_after", paragraph=idx(DRAFT, "3."),
                   text="The petitioner has deep roots in society and will not abscond."))
    nums = numbered(r.draft)
    assert nums[3] == "4. The petitioner has deep roots in society and will not abscond."
    assert nums[4].startswith("5. Invented ground.")
    assert nums[-1].startswith("8. The petitioner has not filed")
    assert {s.number for s in r.draft.ground_sources} == {2, 5}
    assert r.draft.unverified_quotes == 1


def test_delete_renumbers():
    r = run(Change(action="delete", paragraph=idx(DRAFT, "4.")))
    nums = numbered(r.draft)
    assert len(nums) == len(numbered(DRAFT)) - 1
    assert not any("Invented ground" in t for t in nums)
    assert nums[3].startswith("4. The petitioner was arrested")
    assert r.draft.unverified_quotes == 0


def test_fixed_paragraphs_cannot_change():
    r = run(Change(action="replace", paragraph=0, text="IN THE HIGH COURT"))
    assert r.draft is None and "court heading" in r.refused[0]
    assert r.reply == "I did not change the draft."


def test_no_new_paragraph_after_the_prayer():
    r = run(Change(action="insert_after", paragraph=idx(DRAFT, "It is therefore prayed"),
                   text="A further prayer."))
    assert r.draft is None and "before the prayer" in r.refused[0]


def test_fabricated_section_is_refused():
    r = run(Change(action="replace", paragraph=idx(DRAFT, "2."),
                   text="Section 999 of the BNS does not apply to a commercial dispute."))
    assert r.draft is None
    assert r.refused == [("I left paragraph 2 as it was: section 999 was not found in our copy "
                         "of the BNS. Check the number.")]


def test_old_code_section_in_a_new_case_is_refused():
    r = run(Change(action="replace", paragraph=idx(DRAFT, "2."),
                   text="The ingredients of Section 420 IPC are not made out."))
    assert r.draft is None and "under the BNS, not the IPC" in r.refused[0]


def test_judgment_is_refused():
    r = run(Change(action="insert_after", paragraph=idx(DRAFT, "3."),
                   text="As held in Satender Kumar Antil v. CBI, bail is the rule."))
    assert r.draft is None and "judgment" in r.refused[0]


def test_good_and_bad_changes_together():
    r = run(Change(action="replace", paragraph=idx(DRAFT, "2."), text="Section 999 BNS."),
            Change(action="replace", paragraph=idx(DRAFT, "3."),
                   text="Bail is the rule; the petitioner is presumed innocent."))
    assert r.draft is not None and len(r.refused) == 1
    assert r.draft.paragraphs[idx(DRAFT, "2.")].text == DRAFT.paragraphs[idx(DRAFT, "2.")].text


def test_valid_section_is_allowed_and_checked():
    r = run(Change(action="replace", paragraph=idx(DRAFT, "2."),
                   text="Section 318(4) of the BNS needs dishonest inducement at the outset."))
    i = idx(DRAFT, "2.")
    cites = [c for c in r.draft.citations if c.paragraph == i]
    assert [(c.citation.section, c.status) for c in cites] == [("318(4)", "ok")]


def test_every_version_is_verified():
    r = run(Change(action="insert_after", paragraph=idx(DRAFT, "1."),
                   text="Section 318(4) of the BNS needs dishonest inducement."))
    law = CaseLaw(offences="BNS", procedure="BNSS", offence_date=field_date(FIR.occurrence_from))
    fresh = check_citations(r.draft.paragraphs, law)
    assert r.draft.citations == fresh
    assert r.draft.citation_problems == sum(1 for c in fresh if c.status != "ok")


def test_new_figure_is_marked_for_checking():
    r = run(Change(action="replace", paragraph=idx(DRAFT, "3."),
                   text="The petitioner has been in custody for 47 days."))
    notes = [(n.paragraph, n.message) for n in r.draft.notes]
    assert notes == [(idx(DRAFT, "3."), ("Check 47: not in the FIR, your message or the "
                                        "earlier draft."))]


def test_figure_from_the_advocate_is_not_marked():
    r = run(Change(action="insert_after", paragraph=idx(DRAFT, "3."),
                   text="The petitioner earns Rs. 15,000 a month and supports his family."),
            request="add that he earns Rs. 15,000 a month and supports his family")
    assert r.draft.notes == []


def test_lawyer_edits_are_kept():
    edited = DRAFT.model_copy(deep=True)
    i = idx(edited, "1.")
    edited.paragraphs[i].text = "1. Facts as the advocate rewrote them."
    r = run(Change(action="delete", paragraph=idx(edited, "4.")), draft=edited)
    assert r.draft.paragraphs[i].text == "1. Facts as the advocate rewrote them."


def test_number_echoed_by_the_ai_is_stripped():
    r = run(Change(action="replace", paragraph=idx(DRAFT, "3."),
                   text="3. Bail is the rule and jail the exception."))
    assert r.draft.paragraphs[idx(DRAFT, "3.")].text == "3. Bail is the rule and jail the exception."


def test_one_change_per_paragraph():
    i = idx(DRAFT, "3.")
    r = run(Change(action="replace", paragraph=i, text="First."),
            Change(action="replace", paragraph=i, text="Second."))
    assert r.draft.paragraphs[i].text == "3. First."


def test_prompt_marks_fixed_paragraphs_and_carries_the_request():
    p = build_prompt(DOC, FIR, DRAFT, "shorten the facts")
    assert p.startswith("The advocate asks: shorten the facts")
    assert "[P0] (fixed) IN THE COURT" in p
    assert f"[P{idx(DRAFT, '1.')}] 1. It is alleged" in p
    assert "Full FIR text" in p and "Official text of the sections" in p


def test_system_prompt_rules():
    for rule in ("Never invent", "ask for it", "Do not cite judgments", "(fixed)"):
        assert rule in SYSTEM


def test_follow_ups_come_from_the_fixed_list():
    assert set(follow_ups(FIR)) <= set(FOLLOW_UPS) and len(follow_ups(FIR)) == 4
    assert any("co-accused" in f for f in follow_ups(FIR))  # the sample FIR has two accused
    assert not any("co-accused" in f for f in follow_ups(None))


def test_revise_api_round_trip():
    client = TestClient(app)
    body = client.post("/api/ingest", files={"file": ("f.pdf", sample_fir_pdf(),
                                                      "application/pdf")}).json()
    plan = RevisionPlan(changes=[Change(action="delete", paragraph=idx(DRAFT, "4."))],
                        reply="Removed the invented ground.")
    app.dependency_overrides[get_llm] = lambda: FakeLLM(plan)
    try:
        r = client.post("/api/revise", json={
            "document": body["document"], "fir": body["fir"], "draft": DRAFT.model_dump(),
            "request": "remove ground 4", "procedure": "BNSS", "offences": "BNS"})
        empty = client.post("/api/revise", json={
            "document": body["document"], "fir": body["fir"], "draft": DRAFT.model_dump(),
            "request": ""})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200
    out = r.json()
    assert out["reply"] == "Removed the invented ground." and out["draft"]["unverified_quotes"] == 0
    assert empty.status_code == 422


def test_draft_api_returns_follow_ups_and_takes_notes():
    client = TestClient(app)
    body = client.post("/api/ingest", files={"file": ("f.pdf", sample_fir_pdf(),
                                                      "application/pdf")}).json()
    llm = FakeLLM(CANNED_BODY)
    app.dependency_overrides[get_llm] = lambda: llm
    try:
        r = client.post("/api/draft", json={
            "document": body["document"], "fir": body["fir"], "procedure": "BNSS",
            "choices": {"clients": [1], "custody": "in_custody", "earlier_application": "none"},
            "notes": "He is a first-time offender and a student."})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200 and r.json()["follow_ups"] == follow_ups(FIR)
    assert "The advocate's notes" in llm.calls[0]["user"]
    assert "He is a first-time offender and a student." in llm.calls[0]["user"]


def test_classic_page_is_kept():
    r = TestClient(app).get("/classic")
    assert r.status_code == 200 and "Nyaya AI" in r.text


# ---- papers added later in chat (#36): a note of grounds, an earlier order

GROUNDS = from_text("GROUNDS FOR BAIL\n1. The petitioner runs a registered shop since 2015 "
                    "and has 40 regular customers.\n2. He will furnish two local sureties.",
                    "grounds-note.docx", "other")
ORDER = read_order(from_text(SAMPLE_ORDER, "order.pdf", "order"), FakeLLM(OrderReading(
    court="Principal District and Sessions Judge", case_number="Crl.M.P. No. 456 of 2024",
    order_date="20.08.2024", result="rejected", petition_type="regular",
    reasons=[OrderReason(reason="The witnesses may be influenced.",
                         quote="the petitioner may influence the witnesses")])))


def test_papers_and_order_reach_the_prompt():
    p = build_prompt(DOC, FIR, DRAFT, "add the grounds in my note", [GROUNDS], ORDER)
    assert "=== Paper the advocate added: grounds-note.docx ===" in p
    assert "40 regular customers" in p
    assert "Crl.M.P. No. 456 of 2024" in p and "- The witnesses may be influenced." in p
    assert p.index("Paper the advocate added") < p.index("Full FIR text")


def test_long_papers_are_cut_short():
    big = from_text("word " * 10_000, "big.pdf", "other")
    p = build_prompt(None, None, DRAFT, "use it", [big])
    assert "[cut short]" in p and len(p) < 30_000 + sum(len(x.text) for x in DRAFT.paragraphs)


def test_ground_from_a_paper_traces_to_it_and_its_figures_pass():
    plan = RevisionPlan(reply="Added the ground from your note.", changes=[Change(
        action="insert_after", paragraph=idx(DRAFT, "3."),
        text="The petitioner has run a registered shop since 2015 with 40 regular customers.",
        quote="runs a registered shop since 2015")])
    r = revise_draft(DOC, FIR, DRAFT, "add the grounds in my note", FakeLLM(plan),
                     offences="BNS", procedure="BNSS", papers=[GROUNDS])
    src = {s.number: s.evidence for s in r.draft.ground_sources}
    assert src[4].found and src[4].source == "grounds-note.docx" and src[4].page == 1
    assert not [n for n in r.draft.notes if "2015" in n.message or "40" in n.message]
    # the same text without the paper: the figures are flagged
    r2 = revise_draft(DOC, FIR, DRAFT, "add a ground", FakeLLM(plan), offences="BNS",
                      procedure="BNSS")
    assert any("2015" in n.message for n in r2.draft.notes)
    assert {s.number: s.evidence.found for s in r2.draft.ground_sources}[4] is False


def test_fir_quote_keeps_no_source():
    plan = RevisionPlan(reply="Done.", changes=[Change(
        action="replace", paragraph=idx(DRAFT, "2."), text="The complainant paid an advance.",
        quote="paid Rs. 2,00,000/- in cash as advance")])
    r = revise_draft(DOC, FIR, DRAFT, "x", FakeLLM(plan), papers=[GROUNDS])
    ev = {s.number: s.evidence for s in r.draft.ground_sources}[2]
    assert ev.found and ev.source is None


def test_revise_api_takes_papers_and_order():
    client = TestClient(app)
    body = client.post("/api/ingest", files={"file": ("f.pdf", sample_fir_pdf(),
                                                      "application/pdf")}).json()
    llm = FakeLLM(RevisionPlan(reply="That is already in the draft."))
    app.dependency_overrides[get_llm] = lambda: llm
    try:
        r = client.post("/api/revise", json={
            "document": body["document"], "fir": body["fir"], "draft": DRAFT.model_dump(),
            "request": "use my note", "extra": [GROUNDS.model_dump()],
            "order": ORDER.model_dump()})
        many = client.post("/api/revise", json={
            "draft": DRAFT.model_dump(), "request": "x",
            "extra": [GROUNDS.model_dump()] * 9})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200
    assert "40 regular customers" in llm.calls[0]["user"] and "456 of 2024" in llm.calls[0]["user"]
    assert many.status_code == 422
