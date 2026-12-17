from nyaya.law.section_map import rows, to_new, to_old


def test_rows_load_with_valid_status():
    assert len(rows()) >= 40
    assert {r.status for r in rows()} <= {"advocate", "inferred", "disputed"}


def test_no_duplicate_old_sections():
    keys = [(r.old_act, r.old_section) for r in rows()]
    assert len(keys) == len(set(keys))


def test_bail_provisions():
    assert [(r.new_act, r.new_section) for r in to_new("CrPC", "438")] == [("BNSS", "482")]
    assert [(r.new_act, r.new_section) for r in to_new("CrPC", "439")] == [("BNSS", "483")]
    assert [(r.new_act, r.new_section) for r in to_new("CrPC", "167(2)")] == [("BNSS", "187(3)")]


def test_reverse_one_to_many():
    assert {r.old_section for r in to_old("BNS", "316")} == {"406", "409"}


def test_disputed_row_is_marked():
    (r,) = to_new("IPC", "109")
    assert r.status == "disputed"


def test_unmapped_is_empty():
    assert to_new("IPC", "999") == []
