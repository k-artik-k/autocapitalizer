"""settings.py - small, validated JSON settings file."""
import json
import os

from whatsapp_capitalize.apps import BUILTIN_APPS

DEFAULT_ENABLED_APPS = {app.id: app.default_enabled for app in BUILTIN_APPS}
DEFAULTS = {
    "capitalize": True,
    "fix_words": True,
    "all_apps": False,
    "enabled_apps": dict(DEFAULT_ENABLED_APPS),
}
MAX_BYTES = 16384


def _clean_enabled_apps(raw):
    enabled = dict(DEFAULT_ENABLED_APPS)
    if isinstance(raw, dict):
        for app_id in DEFAULT_ENABLED_APPS:
            if isinstance(raw.get(app_id), bool):
                enabled[app_id] = raw[app_id]
    return enabled


def default_settings():
    """Return a fresh copy of the default settings dictionary."""
    return {
        "capitalize": DEFAULTS["capitalize"],
        "fix_words": DEFAULTS["fix_words"],
        "all_apps": DEFAULTS["all_apps"],
        "enabled_apps": dict(DEFAULT_ENABLED_APPS),
    }


def load(path):
    path = os.fspath(path)
    settings = default_settings()
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return settings
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return settings
    if isinstance(data, dict):
        for key in ("capitalize", "fix_words", "all_apps"):
            if isinstance(data.get(key), bool):
                settings[key] = data[key]
        settings["enabled_apps"] = _clean_enabled_apps(data.get("enabled_apps"))
    return settings


def save(path, settings):
    path = os.fspath(path)
    tmp = path + ".tmp"
    clean = {
        "capitalize": bool(settings.get("capitalize", DEFAULTS["capitalize"])),
        "fix_words": bool(settings.get("fix_words", DEFAULTS["fix_words"])),
        "all_apps": bool(settings.get("all_apps", DEFAULTS["all_apps"])),
        "enabled_apps": _clean_enabled_apps(settings.get("enabled_apps")),
    }
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=2)
    os.replace(tmp, path)          # atomic: never leaves a half-written file
