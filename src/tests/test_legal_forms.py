"""The INSEE catégories juridiques: the legal form an entry's SIREN has in the register."""
from directory.legal_forms import LEGAL_FORMS, is_legal_form, legal_form_label


def test_a_form_is_named_the_way_the_register_names_it():
    assert legal_form_label("5458") == "SARL coopérative de production (SCOP)"
    assert legal_form_label("9220") == "Association déclarée"


def test_every_form_the_santé_mentale_directory_holds_is_known():
    # The codes the register gave the porteurs and services found on production, 2026-12-05.
    seen = ["5458", "7364", "9220", "9230", "7410", "5710", "7113", "7112", "7389", "5599", "9300", "5485"]
    assert all(is_legal_form(code) for code in seen)


def test_a_code_the_register_never_issued_has_no_name():
    assert not is_legal_form("0001")
    assert legal_form_label("0001") is None


def test_no_form_is_no_name():
    assert legal_form_label(None) is None


def test_every_code_is_four_ascii_digits_and_has_a_name():
    assert len(LEGAL_FORMS) > 200
    assert all(len(code) == 4 and code.isascii() and code.isdigit() for code in LEGAL_FORMS)
    assert all(name.strip() == name and name for name in LEGAL_FORMS.values())
