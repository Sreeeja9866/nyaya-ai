from nyaya.law.section_map import base, rows, to_new, to_old


def test_rows_load_with_valid_status():
    assert len(rows()) >= 40
    assert {r.status for r in rows()} <= {"advocate", "official", "inferred", "disputed"}
    assert {r.verified for r in rows()} <= {"BPR&D", "BPR&D section", ""}


def test_almost_all_rows_checked_against_official_table():
    unchecked = [f"{r.old_act} {r.old_section}" for r in rows() if not r.verified]
    assert unchecked == ["IPC 143"]


def test_no_duplicate_old_sections():
    keys = [(r.old_act, r.old_section) for r in rows()]
    assert len(keys) == len(set(keys))


def test_bail_provisions():
    assert [(r.new_act, r.new_section) for r in to_new("CrPC", "438")] == [("BNSS", "482")]
    assert [(r.new_act, r.new_section) for r in to_new("CrPC", "439")] == [("BNSS", "483")]
    assert [(r.new_act, r.new_section) for r in to_new("CrPC", "167(2)")] == [("BNSS", "187(3)")]


def test_sub_section_matching():
    assert [r.old_section for r in to_old("BNS", "318(4)")] == ["420"]
    assert [r.old_section for r in to_old("BNS", "316(2)")] == ["406"]
    assert {r.old_section for r in to_old("BNS", "316")} == {"406", "409"}  # bare section
    assert [r.old_section for r in to_old("BNS", "85")] == ["498A"]
    assert [r.old_section for r in to_old("BNS", "64(1)")] == ["376"]  # falls back to 64
    assert to_old("BNS", "318(2)") == []  # 318(2) is IPC 417, not in the map
    assert [r.new_section for r in to_new("IPC", "420")] == ["318(4)"]
    assert [r.new_section for r in to_new("IPC", "324")] == ["118(1)"]


def test_abetment_settled_by_official_table():
    (r,) = to_new("IPC", "109")
    assert r.new_section == "49" and r.status == "official"


def test_base():
    assert base("318(4)") == "318" and base("498A") == "498A" and base("3(5)") == "3"


def test_unmapped_is_empty():
    assert to_new("IPC", "999") == []
