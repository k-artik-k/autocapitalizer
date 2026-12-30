import pytest

from whatsapp_capitalize import autocorrect
from whatsapp_capitalize.sentence_engine import Typist, VK_BACK, VK_RETURN

TEXT_KEY = 0  # Text behavior is driven by ``ch``; platform key codes are only needed for controls.


@pytest.fixture(autouse=True)
def reset_autocorrect_state():
    old_path = autocorrect._path
    old_sig = autocorrect._signature
    old_auto = autocorrect._auto_reload
    old_status = dict(autocorrect._status)
    old_corrections = dict(autocorrect.CORRECTIONS)
    autocorrect.set_auto_reload(True)
    autocorrect._path = None
    autocorrect._signature = None
    autocorrect.CORRECTIONS.clear()
    autocorrect.CORRECTIONS.update(autocorrect.DEFAULTS)
    autocorrect._status = {"custom_count": 0, "skipped": 0, "error": "", "path": None}
    yield
    autocorrect._path = old_path
    autocorrect._signature = old_sig
    autocorrect._auto_reload = old_auto
    autocorrect._status = old_status
    autocorrect.CORRECTIONS.clear()
    autocorrect.CORRECTIONS.update(old_corrections)


def type_text(typist, text):
    return [typist.process(TEXT_KEY, character) for character in text]


def test_capitalizes_the_start_of_messages_and_sentences():
    typist = Typist()

    plans = type_text(typist, "hello. world")

    assert [plan.text for plan in plans if plan] == ["H", "W"]


def test_does_not_end_a_sentence_after_known_abbreviations():
    typist = Typist()

    plans = type_text(typist, "e.g. this")

    assert [plan.text for plan in plans if plan] == ["E"]


def test_abbreviations_inside_parens_and_new_abbreviations():
    typist = Typist()

    assert [p.text for p in type_text(typist, "hi (e.g. test) etc. more") if p] == ["H"]


def test_corrects_a_word_and_allows_immediate_undo():
    typist = Typist()
    type_text(typist, "dont")

    correction = typist.process(TEXT_KEY, " ")
    undo = typist.process(VK_BACK, "")

    assert correction.text == "Don't "
    assert correction.backspaces == 4
    assert undo.text == "Dont"
    assert undo.backspaces == len("Don't") + 1


def test_undo_at_start_restores_sentence_start_when_deleted():
    typist = Typist()
    type_text(typist, "im ")
    typist.process(VK_BACK, "")   # undo -> Im
    typist.process(VK_BACK, "")   # delete m
    typist.process(VK_BACK, "")   # delete I

    plan = typist.process(TEXT_KEY, "h")

    assert plan is not None
    assert plan.text == "H"


def test_custom_corrections_reload_when_the_file_changes(tmp_path):
    autocorrect.set_folder(tmp_path)
    (tmp_path / "my_corrections.txt").write_text("omw = on my way\n", encoding="utf-8")
    typist = Typist()
    type_text(typist, "omw")

    plan = typist.process(TEXT_KEY, " ")

    assert plan.text == "On my way "
    assert plan.backspaces == 3


def test_enter_corrects_a_word_and_keeps_the_enter_key():
    typist = Typist()
    type_text(typist, "cant")

    plan = typist.process(VK_RETURN, "")

    assert plan.text == "Can't"
    assert plan.backspaces == 4
    assert plan.vk_after == VK_RETURN


def test_period_does_not_mangle_domains_filenames_or_ie():
    typist = Typist()

    for sample in ("hi i.e. test", "hi dont.com", "hi im.jpg", "hi whats.app"):
        typist.reset()
        plans = [(ch, p) for ch, p in zip(sample, type_text(typist, sample)) if p]
        assert plans == [("h", plans[0][1])]
        assert plans[0][1].text == "H"


def test_trailing_period_still_fixes_contractions_on_space_and_enter():
    typist = Typist()
    type_text(typist, "hi dont.")

    fix = typist.process(TEXT_KEY, " ")
    undo = typist.process(VK_BACK, "")

    assert fix.backspaces == len("dont.")
    assert fix.text == "don't. "
    assert undo.backspaces == len("don't.") + 1
    assert undo.text == "dont."

    typist.reset()
    type_text(typist, "cant.")
    enter_fix = typist.process(VK_RETURN, "")
    assert enter_fix.backspaces == len("cant.")
    assert enter_fix.text == "Can't."
    assert enter_fix.vk_after == VK_RETURN


def test_long_custom_replacement_can_be_undone_completely(tmp_path):
    long_value = "a" * 100
    (tmp_path / "my_corrections.txt").write_text(f"longval = {long_value}\n", encoding="utf-8")
    autocorrect.set_folder(tmp_path)
    typist = Typist()
    type_text(typist, "hi longval")

    fix = typist.process(TEXT_KEY, " ")
    undo = typist.process(VK_BACK, "")

    assert fix.text == long_value + " "
    assert undo.backspaces == len(long_value) + 1 <= Typist.MAX_BACKSPACES
    assert undo.text == "longval"


def test_utf8_bom_leading_apostrophe_unicode_digits_and_mixed_case(tmp_path):
    content = (
        "\ufeff"
        "omw = on my way\n"
        "'sup = what's up\n"
        "iphone = iPhone\n"
        "2mrw = tomorrow\n"
        "café = coffee\n"
        "bad line without equals\n"
        "123 = rejected\n"
    )
    (tmp_path / "my_corrections.txt").write_bytes(content.encode("utf-8"))
    autocorrect.set_folder(tmp_path)

    status = autocorrect.status()
    assert status["custom_count"] == 5
    assert status["skipped"] == 2
    assert status["error"] == ""

    assert autocorrect.fix_for("omw") == ("", "omw", "on my way")
    assert autocorrect.fix_for("'sup") == ("", "'sup", "what's up")
    assert autocorrect.fix_for("Iphone") == ("", "Iphone", "iPhone")
    assert autocorrect.fix_for("2mrw") == ("", "2mrw", "tomorrow")
    assert autocorrect.fix_for("café") == ("", "café", "coffee")


def test_openers_match_sentence_engine_and_autocorrect():
    for opener in ("{", "\u201c", "\u00bf", "\u00a1", "("):
        typist = Typist()
        type_text(typist, f"hi {opener}dont")
        plan = typist.process(TEXT_KEY, " ")
        assert plan is not None
        assert plan.text == "don't "


def test_multi_char_uppercase_tracks_seg_len_accurately():
    typist = Typist()
    p1 = typist.process(TEXT_KEY, "\u00df")  # ß -> SS
    assert p1.text == "SS"
    assert typist.t.seg_len == 2

    typist.process(VK_BACK, "")  # deletes one S
    assert typist.t.seg_len == 1
    assert typist.t.state == "neutral"

    assert typist.process(TEXT_KEY, "a") is None  # stays lowercase after remaining S


def test_oversized_or_invalid_corrections_file_reports_error(tmp_path):
    path = tmp_path / "my_corrections.txt"
    path.write_bytes(b"a" * (autocorrect.MAX_FILE_BYTES + 1))
    autocorrect.set_folder(tmp_path)
    assert "larger than" in autocorrect.status()["error"]

    path.write_bytes(b"\xff\xfe\x00\x00")
    autocorrect.reload_if_changed(force=True)
    assert "UTF-8" in autocorrect.status()["error"]


def test_auto_reload_can_be_disabled_for_hook_thread(tmp_path):
    path = tmp_path / "my_corrections.txt"
    path.write_text("omw = on my way\n", encoding="utf-8")
    autocorrect.set_folder(tmp_path)
    autocorrect.set_auto_reload(False)

    path.write_text("omw = right there\n", encoding="utf-8")
    assert autocorrect.fix_for("omw") == ("", "omw", "on my way")

    autocorrect.reload_if_changed()
    assert autocorrect.fix_for("omw") == ("", "omw", "right there")
