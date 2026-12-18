"""CI gate (#14): the deterministic stages must score 100% on the gold set."""
import pytest

from nyaya.devtools.sample_analysis import CANNED
from nyaya.evals.__main__ import main
from nyaya.evals.gold import GOLD
from nyaya.evals.score import ai_paragraphs, invented, run_case
from nyaya.llm.fake import FakeLLM


@pytest.mark.parametrize("g", GOLD, ids=[g.id for g in GOLD])
def test_form_and_law_stages(g):
    r = run_case(g)
    failed = [f"[{c.stage}] {c.name}: {c.detail}" for c in r.checks if not c.ok]
    assert not failed, failed
    assert r.score("form")[1] > 0 and r.score("law")[1] > 0


def test_gold_ids_unique_and_five():
    assert len({g.id for g in GOLD}) == len(GOLD) == 5


def test_invented_dates_and_amounts():
    fir = "On 15.06.2024 he paid Rs. 2,00,000/- and on 25-06-2024 called."
    assert invented("On 15-06-2024 Rs.2,00,000 was paid; 25.06.2024", fir) == []
    assert invented("On 16.06.2024 Rs. 3,00,000 was paid", fir) == ["16.06.2024", "Rs. 300000"]
    # "numbers 420" is a section, not rupees; ₹ counts as rupees.
    assert invented("section numbers 420 and 406; ₹ 5,000", fir) == ["Rs. 5000"]


def test_ai_stages_run_with_a_fake():
    from nyaya.devtools.sample_analysis import CANNED_BODY

    def reply(system, user):
        return CANNED_BODY if "bail petitions" in system else CANNED

    r = run_case(GOLD[0], FakeLLM(reply))
    stages = {c.stage for c in r.checks}
    assert {"analysis", "draft"} <= stages
    by_name = {c.name: c for c in r.checks}
    # The canned analysis has one invented quote and the canned draft one invented ground:
    assert not by_name["every quote found in the FIR"].ok
    assert not by_name["every ground quote found in the FIR"].ok
    assert by_name["contains '15.06.2024'"].ok


def test_ai_paragraphs_excludes_rule_closing():
    from nyaya.devtools.sample_analysis import CANNED_BODY
    from nyaya.drafting.petition import Choices, draft_petition
    from nyaya.evals.score import read

    doc, fir = read(GOLD[0])
    d = draft_petition(doc, fir, None, Choices(clients=[1], custody="in_custody",
                                               earlier_application="none"),
                       "BNSS", FakeLLM(CANNED_BODY))
    ai = ai_paragraphs(d)
    assert len(ai) == 1 + len(CANNED_BODY.grounds)
    assert ai[0].startswith("1. It is alleged")


def test_cli_without_ai(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "form" in out and "100%" in out


def test_summary_over_runs_finds_unstable_checks():
    from nyaya.evals.__main__ import main, summarise
    from nyaya.evals.score import CaseResult

    def run(ok_grounds: bool, cost: float) -> list[CaseResult]:
        r = CaseResult("FIR-001", cost_usd=cost, seconds={"analysis": 20.0, "draft": 10.0})
        r.add("draft", "4 to 7 grounds", ok_grounds)
        r.add("draft", "no cited judgments", True)
        r.add("law", "procedure code", False)
        return [r]

    s = summarise([run(True, 0.10), run(False, 0.14), run(True, 0.12)])
    assert s["stages"]["draft"] == {"passed": 5, "checks": 6, "worst_run": [1, 2]}
    assert [u["check"] for u in s["unstable"]] == ["4 to 7 grounds"]
    assert [u["check"] for u in s["always_failed"]] == ["procedure code"]
    assert s["cost_per_fir"] == 0.12 and s["cost_max"] == 0.14
    assert main(["--runs", "2"]) == 0  # the free stages, twice: all pass
