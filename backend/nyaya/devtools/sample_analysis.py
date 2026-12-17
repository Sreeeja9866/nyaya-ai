"""A canned AI answer for the synthetic FIR, used by tests with FakeLLM.

Most quotes are real words from nyaya.devtools.sample_fir; one is invented on purpose so
the grounding check has something to catch. Never shown to users as if the AI wrote it.
"""
from nyaya.analysis.case import Allegation, CaseAnalysis, Event, Observation, SectionCheck
from nyaya.drafting.petition import Ground, PetitionBody

CANNED_BODY = PetitionBody(
    facts="It is alleged that on 15.06.2024 the accused visited the shop of the de facto "
          "complainant and took an advance of Rs. 2,00,000/- for goods [details].",
    grounds=[
        Ground(text="The dispute is commercial in nature.",
               quote="paid Rs. 2,00,000/- in cash as advance"),
        Ground(text="Bail is the rule and jail the exception.", quote=""),
        Ground(text="Invented ground.", quote="the petitioner confessed to the police"),
    ],
)

CANNED = CaseAnalysis(
    summary="Synthetic cheating case over an advance of Rs. 2,00,000.",
    chronology=[Event(
        date="15.06.2024", what="Accused visited the shop and offered goods.",
        quote="on 15.06.2024 at about 11:00 hours, the accused persons A-1 and A-2 visited his shop",
    )],
    allegations=[Allegation(
        accused="all accused", act="Took an advance and did not deliver.", specific=False,
        quote="Believing them, the complainant paid Rs. 2,00,000/- in cash as advance",
    )],
    section_checks=[
        SectionCheck(section="BNS 318(4)", covers="Cheating", fit="fits", reason="Inducement.",
                     quote="offered to supply goods at a discounted rate"),
        SectionCheck(section="BNS 316(2)", covers="Criminal breach of trust", fit="unclear",
                     reason="No entrustment stated.", quote=""),
    ],
    observations=[
        Observation(point="Delay in reporting", side="for_bail", detail="Six weeks.",
                    quote="The complainant waited for the accused to deliver the goods"),
        Observation(point="Threats", side="against_bail", detail="Invented by the AI.",
                    quote="the accused threatened to kill the complainant"),
    ],
    questions_for_lawyer=["Are the accused in custody?"],
)
