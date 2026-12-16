from nyaya.law.section_map import to_new, to_old


def test_anticipatory_bail_mapping():
    assert to_new("CrPC", "438") == ("BNSS", "482")
    assert to_old("BNSS", "482") == ("CrPC", "438")


def test_unmapped_returns_none():
    assert to_new("IPC", "999") is None
