import json

from whatsapp_capitalize import settings


def test_settings_round_trip_and_ignore_unknown_values(tmp_path):
    path = tmp_path / "settings.json"
    settings.save(
        path,
        {
            "capitalize": False,
            "fix_words": True,
            "all_apps": True,
            "enabled_apps": {"whatsapp": True, "discord": False, "unknown": True},
            "unknown": False,
        },
    )

    loaded = settings.load(path)
    assert loaded["capitalize"] is False
    assert loaded["fix_words"] is True
    assert loaded["all_apps"] is True
    assert loaded["enabled_apps"]["whatsapp"] is True
    assert loaded["enabled_apps"]["discord"] is False
    assert "unknown" not in loaded
    assert "unknown" not in loaded["enabled_apps"]


def test_old_two_key_settings_still_load_with_new_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"capitalize": False, "fix_words": True}), encoding="utf-8-sig")

    loaded = settings.load(path)
    assert loaded["capitalize"] is False
    assert loaded["fix_words"] is True
    assert loaded["all_apps"] is False
    assert loaded["enabled_apps"]["whatsapp"] is True
    assert loaded["enabled_apps"]["telegram"] is True


def test_invalid_settings_fall_back_to_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("not json", encoding="utf-8")

    assert settings.load(path) == settings.default_settings()
