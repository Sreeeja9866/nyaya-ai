from nyaya.devtools.sample_fir import sample_fir_pdf
from nyaya.devtools.simple_pdf import make_pdf
from nyaya.ingestion.cctns import (
    SectionRef,
    canonical_act,
    format_address,
    parse_cctns,
    parse_sections,
)
from nyaya.ingestion.pdf import ingest

FIR = parse_cctns(ingest(sample_fir_pdf()))


def test_header_fields_with_page_and_quote():
    assert FIR is not None
    assert FIR.fir_number.value == "0123/2024"
    assert FIR.fir_date.value == "01-08-2024"
    assert FIR.year.value == "2024"
    assert FIR.district.value == "Sample District"
    assert FIR.police_station.value == "Synthetic Nagar"
    assert FIR.fir_number.page == 1
    assert "FIR No. 0123/2024" in FIR.fir_number.quote


def test_sections_parsed_from_justified_text():
    assert FIR.acts_sections.value == "318(4),316(2),r/w 3(5) BNS"
    assert [(s.act, s.section) for s in FIR.sections] == [
        ("BNS", "318(4)"), ("BNS", "316(2)"), ("BNS", "3(5)")]


def test_occurrence_and_reporting():
    assert FIR.occurrence_day.value == "Saturday"
    assert FIR.occurrence_from.value == "15-06-2024 11:00:00"
    assert FIR.occurrence_to.value == "15-06-2024 11:30:00"
    assert FIR.information_received.value == "01-08-2024 14:30:00"
    assert FIR.gd_entry.value == "12"
    assert FIR.information_type.value == "Written"
    assert FIR.place_distance.value == "2KMS, North"
    assert FIR.place_address.value == (
        "Shop No. 4, Sample Market, Synthetic Nagar, Sample Mandal, Sample District, Telangana")


def test_complainant():
    c = FIR.complainant
    assert c.name.value == "K. Example" and c.relative_name.value == "R. Example"
    assert c.age.value == "52 Years" and c.nationality.value == "India"
    assert c.caste is None  # blank on the form: None, not a guess
    assert c.occupation.value == "Trader"
    assert c.address.value == (
        "1-2-3, Sample Colony, Sample Mandal, Sample District, Telangana 500000")


def test_accused_span_pages_and_blank_fields_stay_blank():
    a1, a2 = FIR.accused
    assert (a1.serial, a1.name.value, a1.gender.value, a1.age.value) == (
        1, "A. Testperson", "Male", "34")
    assert a1.name.page == 1 and a1.gender.page == 2
    assert a1.occupation is None and a1.caste is None
    assert a1.address.value == "Placeholder Street, Sample Mandal, Sample District, Telangana 500000"
    assert a2.occupation.value == "Driver"


def test_narratives_and_officer():
    assert FIR.delay_reason.value.startswith("The complainant waited")
    assert FIR.property_value.value == "Rs. 2,00,000/-"
    assert FIR.complaint.value.startswith("The complainant states that on 15.06.2024")
    assert FIR.complaint.value.endswith("switched off their phones.")
    assert FIR.complaint.page == 3
    assert FIR.officer_name.value == "T. Officer" and FIR.officer_rank.value == "SI No 0000"
    assert FIR.dispatched_to_court.value == "01-08-2024 16:00:00"
    assert FIR.missing == []


def test_not_a_cctns_form():
    doc = ingest(make_pdf(["A letter that is long enough to be read as typed text. " * 4]))
    assert parse_cctns(doc) is None


def test_parse_sections_multiple_acts():
    assert parse_sections("324 IPC, 3(1)(r)(s) SC/ST(POA) Act") == [
        SectionRef(act="IPC", section="324"), SectionRef(act="SC/ST Act", section="3(1)(r)(s)")]


def test_parse_sections_without_act():
    assert parse_sections("420, 406") == [
        SectionRef(act="", section="420"), SectionRef(act="", section="406")]


def test_canonical_act():
    assert canonical_act("Cr.P.C") == "CrPC"
    assert canonical_act("NDPS Act, 1985") == "NDPS Act"
    assert canonical_act("Arms  Act") == "Arms Act"


def test_format_address_glued_state():
    s = "House No Area/Mandal Wankdi Street/Village X City/District Y ZABADState TELANGANA PIN 1"
    assert format_address(s) == "X, Wankdi Mandal, Y Zabad, Telangana 1"
