"""Standard petition templates (#37): fixed, versioned, and the only source of the formal text."""
import io
import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient

from nyaya.analysis.order import OrderReading, OrderReason, read_order
from nyaya.api.app import app
from nyaya.devtools.sample_analysis import CANNED_BODY
from nyaya.devtools.sample_documents import SAMPLE_ORDER
from nyaya.devtools.sample_fir import sample_fir_pdf
from nyaya.drafting import templates
from nyaya.drafting.petition import Choices, draft_petition, frame
from nyaya.drafting.revise import Change, RevisionPlan, build_prompt, revise_draft
from nyaya.ingestion.cctns import parse_cctns
from nyaya.ingestion.documents import from_text
from nyaya.ingestion.pdf import ingest
from nyaya.llm.fake import FakeLLM

DOC = ingest(sample_fir_pdf())
FIR = parse_cctns(DOC)
ORDER = read_order(from_text(SAMPLE_ORDER, "order.pdf", "order"), FakeLLM(OrderReading(
    court="Principal District and Sessions Judge, Sample District",
    case_number="Crl.M.P. No. 456 of 2024", order_date="20.08.2024", result="rejected",
    petition_type="regular",
    reasons=[OrderReason(reason="x", quote="the petitioner may influence the witnesses")])))
GOLDEN = Path(__file__).parent / "golden" / "petitions.json"

# Every template version ever released, with its fingerprint. A released template never
# changes: a new format is a new version, added here and in index.json.
RELEASED = {
    "district-court@1": "5afaa172dd0f1a010a5f94fbb40e4450368fa318d02c4c233f53be924c524587",
    "high-court@1": "428c96e3a2d0797ae1433bfeb1b3e846a28f62d87cca0a71358a318004ba373e",
}


# ---------------------------------------------------------------- fixed and versioned

def test_released_templates_never_change():
    entries = {f"{e['id']}@{e['version']}": e for e in templates.manifest()["templates"]}
    for key, sha in RELEASED.items():
        assert key in entries, f"{key} was removed from index.json; released templates stay"
        assert entries[key]["sha256"] == sha, f"{key}'s recorded fingerprint was changed"
        data = (templates.DIR / entries[key]["file"]).read_bytes()
        assert templates.fingerprint(data) == sha, (
            f"{entries[key]['file']} was edited. Released templates are fixed: restore it and "
            f"add the new text as the next version.")


def test_every_template_in_the_index_is_released_here():
    keys = {f"{e['id']}@{e['version']}" for e in templates.manifest()["templates"]}
    assert keys == set(RELEASED), "add a new template version to RELEASED in this test too"


def test_each_court_has_a_current_template():
    assert templates.current("sessions").key == "district-court@1"
    assert templates.current("high_court").key == "high-court@1"
    assert {templates.current(c).court for c in templates.COURTS} == set(templates.COURTS)


def test_fingerprint_ignores_windows_line_endings():
    assert templates.fingerprint(b"a\r\nb\n") == templates.fingerprint(b"a\nb\n")


def test_an_edited_template_is_refused(tmp_path):
    entry = next(e for e in templates.manifest()["templates"] if e["id"] == "district-court")
    shutil.copy(templates.DIR / entry["file"], tmp_path / entry["file"])
    assert templates.load(entry, tmp_path).key == "district-court@1"
    f = tmp_path / entry["file"]
    f.write_text(f.read_text(encoding="utf-8").replace("Hon'ble", "Honourable"), encoding="utf-8")
    with pytest.raises(templates.TemplateError, match="has changed since it was recorded"):
        templates.load(entry, tmp_path)


@pytest.mark.parametrize("bad, why", [
    ("[huge] Text", "expected"), ("[body sometimes] Text", "unknown flag"),
    ("[body kind=maybe] Text", "unknown flag"), ("{SIGNATURE}", "unknown slot"),
])
def test_malformed_templates_are_refused(bad, why):
    with pytest.raises(templates.TemplateError, match=why):
        templates.parse("{PETITIONERS}\n{FACTS}\n{GROUNDS}\n" + bad)


def test_each_slot_appears_once():
    with pytest.raises(templates.TemplateError, match="exactly once"):
        templates.parse("{PETITIONERS}\n{FACTS}\n{GROUNDS}\n{FACTS}")


# ---------------------------------------------------------------- what the templates produce

@pytest.mark.parametrize("court", templates.COURTS)
@pytest.mark.parametrize("custody", ["in_custody", "not_arrested"])
@pytest.mark.parametrize("clients", [[1], [1, 2]])
@pytest.mark.parametrize("earlier", ["none", "details", "order"])
def test_every_case_fills_every_field(court, custody, clients, earlier):
    c = Choices(clients=clients, custody=custody, court=court,
                earlier_application="none" if earlier == "none" else "yes")
    out = frame(FIR, "BNSS", c, ORDER if earlier == "order" else None).render(["F."], ["G."])
    text = "\n".join(r.text for r in out)
    assert "{" not in text and "}" not in text
    assert [r.number for r in out if r.number] == list(range(1, 6))  # facts, ground, 3 closing
    assert sum(1 for r in out if r.text.startswith("It is therefore prayed")) == 1


def _golden_cases():
    for court in templates.COURTS:
        for custody in ("in_custody", "not_arrested"):
            for clients in ([1], [1, 2]):
                yield f"{court}|{custody}|{len(clients)}", Choices(
                    clients=clients, custody=custody, court=court, earlier_application="none")
    yield "high_court|order", Choices(clients=[1], custody="in_custody", court="high_court",
                                      earlier_application="yes")


def _render_all() -> dict:
    year = str(date.today().year)
    out = {}
    for key, c in _golden_cases():
        d = draft_petition(DOC, FIR, None, c, "BNSS", FakeLLM(CANNED_BODY), offences="BNS",
                           order=ORDER if key.endswith("order") else None)
        out[key] = {"template": d.template,
                    "paragraphs": [[p.style, p.text.replace(year, "{YEAR}")]
                                   for p in d.paragraphs]}
    return out


def test_petitions_match_the_recorded_output():
    """The whole petition, word for word, for each court and case, as recorded when the
    templates were released. Regenerate only together with a new template version."""
    assert _render_all() == json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_draft_records_its_template():
    hc = Choices(clients=[1], custody="in_custody", earlier_application="none", court="high_court")
    d = draft_petition(DOC, FIR, None, hc, "BNSS", FakeLLM(CANNED_BODY))
    assert d.template == "high-court@1"
    assert d.template_title == ("Criminal petition for bail before the High Court for the State "
                                "of Telangana, version 1")


def test_sample_shows_every_variant_labelled():
    lines = [t for _, t in templates.sample(templates.current("sessions"))]
    assert any(t.startswith("(Regular bail only) [N]. The petitioner was arrested") for t in lines)
    assert any(t.startswith("(Anticipatory bail only) It is therefore prayed") for t in lines)
    assert any(t.startswith("(Earlier bail petition, order uploaded)") for t in lines)
    assert "1. [Facts of the case, written from the FIR]" in lines


# ---------------------------------------------------------------- recognising template text

def test_template_text_is_recognised_with_or_without_its_number():
    key = "district-court@1"
    assert templates.is_template_text(key, "9. The petitioner is ready to abide by any "
                                           "conditions this Hon'ble Court may impose, and "
                                           "undertakes to cooperate with the investigation and "
                                           "not to tamper with evidence or influence witnesses.")
    assert templates.is_template_text(key, "The petitioner was arrested in this crime on "
                                           "03.08.2024 and is in judicial custody since then.")
    assert not templates.is_template_text(key, "2. The dispute is purely civil.")
    assert not templates.is_template_text(None, "The petitioner was arrested in this crime on "
                                                "[date of arrest] and is in judicial custody "
                                                "since then.")


@pytest.mark.parametrize("new, ok", [
    ("The petitioner was arrested in this crime on 03.08.2024 and is in judicial custody since then.", True),
    ("The petitioner was arrested in this crime on [date of arrest] and is in judicial custody since then.", True),
    ("The petitioner was arrested on 03.08.2024 and is in custody.", False),
    ("The petitioner was arrested in this crime on " + "x" * 200 + " and is in judicial custody since then.", False),
])
def test_only_blanks_may_be_filled(new, ok):
    old = ("The petitioner was arrested in this crime on [date of arrest] and is in judicial "
           "custody since then.")
    assert templates.only_fills_blanks(old, new) is ok


# ---------------------------------------------------------------- chat revisions keep the template

ONE = Choices(clients=[1], custody="in_custody", earlier_application="none")
DRAFT = draft_petition(DOC, FIR, None, ONE, "BNSS", FakeLLM(CANNED_BODY), offences="BNS")


def idx(start: str, draft=DRAFT) -> int:
    return next(i for i, p in enumerate(draft.paragraphs) if p.text.split(". ", 1)[-1].startswith(start)
                or p.text.startswith(start))


def revise(*changes, draft=DRAFT):
    return revise_draft(DOC, FIR, draft, "x", FakeLLM(RevisionPlan(reply="Done.",
                                                                   changes=list(changes))),
                        offences="BNS", procedure="BNSS")


def test_ai_may_fill_a_blank_in_template_text():
    i = idx("The petitioner was arrested")
    r = revise(Change(action="replace", paragraph=i, text=(
        "The petitioner was arrested in this crime on 03.08.2024 and is in judicial custody "
        "since then.")))
    assert r.draft.paragraphs[i].text.endswith("on 03.08.2024 and is in judicial custody since then.")
    assert not r.refused


def test_ai_may_not_rewrite_or_delete_template_text():
    i, j = idx("The petitioner is ready to abide"), idx("It is therefore prayed")
    r = revise(Change(action="replace", paragraph=i, text="The petitioner will obey every condition."),
               Change(action="delete", paragraph=j))
    assert r.draft is None
    assert len(r.refused) == 2 and all("standard text from the court's template" in x
                                       for x in r.refused)


def test_new_ground_after_template_text_goes_with_the_grounds():
    i = idx("The petitioner is ready to abide")
    r = revise(Change(action="insert_after", paragraph=i, text="The petitioner is a student."))
    texts = [p.text for p in r.draft.paragraphs]
    new = next(k for k, t in enumerate(texts) if t.endswith("The petitioner is a student."))
    assert texts[new + 1].split(". ", 1)[1].startswith("The petitioner was arrested")


def test_text_the_lawyer_rewrote_is_theirs_to_change():
    i = idx("The petitioner is ready to abide")
    paras = list(DRAFT.paragraphs)
    paras[i] = paras[i].model_copy(update={"text": "8. The petitioner will abide by conditions."})
    edited = DRAFT.model_copy(update={"paragraphs": paras})
    r = revise(Change(action="replace", paragraph=i, text="The petitioner will abide by any "
                                                          "condition imposed."), draft=edited)
    assert r.draft is not None and not r.refused


def test_a_lawyers_own_draft_has_no_template():
    own = DRAFT.model_copy(update={"template": None, "template_title": None})
    r = revise(Change(action="delete", paragraph=idx("It is therefore prayed")), draft=own)
    assert r.draft is not None


def test_prompt_marks_template_paragraphs():
    p = build_prompt(DOC, FIR, DRAFT, "x")
    assert "(standard) 6. The petitioner is ready to abide" in p
    assert "(standard) It is therefore prayed" in p
    assert "] 2. The dispute is commercial" in p  # the AI's own grounds are not marked


# ---------------------------------------------------------------- the templates page

def test_templates_api_page_and_word_sample():
    client = TestClient(app)
    listed = client.get("/api/templates").json()
    assert {t["key"] for t in listed if t["current"]} == {"district-court@1", "high-court@1"}
    page = client.get("/templates")
    assert page.status_code == 200
    assert "Bail petition before the District and Sessions Court, Telangana, version 1" in page.text
    assert "IN THE HIGH COURT FOR THE STATE OF TELANGANA AT HYDERABAD" in page.text
    w = client.get("/templates/high-court/v1.docx")
    assert w.status_code == 200
    text = "\n".join(p.text for p in Document(io.BytesIO(w.content)).paragraphs)
    assert text.startswith("STANDARD TEMPLATE: CRIMINAL PETITION FOR BAIL BEFORE THE HIGH COURT")
    assert "(Regular bail only)" in text
    assert client.get("/templates/high-court/v9.docx").status_code == 404
