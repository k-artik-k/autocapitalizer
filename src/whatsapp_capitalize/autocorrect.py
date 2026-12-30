"""
autocorrect.py - contraction / "i" fixes, plus custom rules from my_corrections.txt.

Only whole words are changed, and only when finished (space, punctuation, Enter).
Words containing dots, @, slashes, colons or underscores (links, emails, paths)
are left alone.

The replacement text is typed into your chats, so my_corrections.txt is treated
as untrusted: size-capped (64 KB), entry-capped (500), UTF-8 (BOM allowed),
keys must contain at least one letter (letters, digits, apostrophe only, max 40),
and values must be short printable text (max 120 characters).
"""
import os
import re
import threading

DEFAULTS = {
    # I
    "i": "I", "im": "I'm", "ive": "I've",
    "i'm": "I'm", "i've": "I've", "i'll": "I'll", "i'd": "I'd",
    # negatives
    "dont": "don't", "doesnt": "doesn't", "didnt": "didn't", "cant": "can't",
    "wont": "won't", "isnt": "isn't", "arent": "aren't", "wasnt": "wasn't",
    "werent": "weren't", "hasnt": "hasn't", "havent": "haven't", "hadnt": "hadn't",
    "wouldnt": "wouldn't", "couldnt": "couldn't", "shouldnt": "shouldn't",
    # have
    "wouldve": "would've", "couldve": "could've", "shouldve": "should've",
    "weve": "we've", "youve": "you've", "theyve": "they've",
    # is / are / will
    "lets": "let's", "thats": "that's", "whats": "what's", "heres": "here's",
    "theres": "there's", "wheres": "where's", "hows": "how's", "whos": "who's",
    "hes": "he's", "shes": "she's", "youre": "you're", "theyre": "they're",
    "youll": "you'll", "theyll": "they'll", "itll": "it'll",
}
# Deliberately NOT included because they are real words: ill, id, hell, well, were, its, wed, shed.
# Add them yourself in my_corrections.txt if you want them.

MAX_FILE_BYTES = 64 * 1024
MAX_ENTRIES = 500
MAX_KEY_LEN = 40
MAX_VALUE_LEN = 120
OPEN_PREFIX_CHARS = "\"'([{\u00bf\u00a1\u201c\u2018"
_OPEN_PREFIX_SET = set(OPEN_PREFIX_CHARS)
_WORD_CHAR_RE = re.compile(r"^[\w']+$", re.UNICODE)

CORRECTIONS = dict(DEFAULTS)
_lock = threading.Lock()
_path = None
_signature = None
_auto_reload = True
_status = {"custom_count": 0, "skipped": 0, "error": "", "path": None}


def _is_valid_key(key):
    """Return True if key is 1..40 letters/digits/apostrophes with at least one letter."""
    if not (1 <= len(key) <= MAX_KEY_LEN):
        return False
    if "_" in key or not _WORD_CHAR_RE.match(key):
        return False
    return any(ch.isalpha() for ch in key)


def clean_entry(key, value):
    """Return a safe (key, value) pair, or None if the entry should be ignored."""
    key, value = key.strip().lower(), value.strip()
    if not _is_valid_key(key):
        return None
    if not (1 <= len(value) <= MAX_VALUE_LEN) or not value.isprintable():
        return None        # also rejects tabs, newlines, zero-width and bidi control characters
    return key, value


def set_auto_reload(enabled):
    """Disable disk checks inside fix_for() when a background thread handles reloads."""
    global _auto_reload
    with _lock:
        _auto_reload = bool(enabled)


def set_folder(folder):
    """Look for my_corrections.txt in this folder and load it right away."""
    global _path
    with _lock:
        _path = os.path.join(os.fspath(folder), "my_corrections.txt")
    reload_if_changed(force=True)


def status():
    """Return a copy of the latest load status: custom_count, skipped, error, path."""
    with _lock:
        return dict(_status)


def reload_if_changed(force=False):
    """Reload my_corrections.txt if its size or nanosecond mtime changed."""
    global _signature, _status
    with _lock:
        path = _path
        prev_sig = _signature
    if not path:
        return False

    try:
        st = os.stat(path)
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        sig = None

    if not force and sig == prev_sig:
        return False

    updated = dict(DEFAULTS)
    custom_count = 0
    skipped = 0
    error = ""

    if sig is not None:
        if sig[1] > MAX_FILE_BYTES:
            error = f"my_corrections.txt is larger than {MAX_FILE_BYTES // 1024} KB and was ignored."
        else:
            try:
                with open(path, encoding="utf-8-sig") as f:
                    for line in f:
                        line = line.strip()
                        if not line or line.startswith("#"):
                            continue
                        if "=" not in line:
                            skipped += 1
                            continue
                        key, value = line.split("=", 1)
                        entry = clean_entry(key, value)
                        if not entry:
                            skipped += 1
                            continue
                        if custom_count >= MAX_ENTRIES:
                            error = f"Only the first {MAX_ENTRIES} custom corrections were loaded."
                            break
                        updated[entry[0]] = entry[1]
                        custom_count += 1
            except (OSError, UnicodeDecodeError):
                updated = dict(DEFAULTS)
                custom_count = 0
                error = "Could not read my_corrections.txt as UTF-8 text."

    with _lock:
        if path != _path:
            return False
        _signature = sig
        CORRECTIONS.clear()
        CORRECTIONS.update(updated)
        _status = {
            "custom_count": custom_count,
            "skipped": skipped,
            "error": error,
            "path": path,
        }
    return True


def _split_prefix_core(word):
    """Split leading opener punctuation from the word core."""
    idx = 0
    while idx < len(word) and word[idx] in _OPEN_PREFIX_SET:
        idx += 1
    if idx >= len(word):
        return None
    return word[:idx], word[idx:]


def _apply_case(core, target):
    """Preserve ALL CAPS or leading capital, without breaking mixed-case names like iPhone."""
    if len(core) > 1 and core.isupper():
        return target.upper()
    if core[0].isupper():
        if target[0].islower() and any(ch.isupper() for ch in target[1:]):
            return target
        return target[0].upper() + target[1:]
    return target


def fix_for(word, check_reload=None):
    """
    word = everything typed since the last space.
    Returns (prefix, original, replacement) or None.
    """
    should_reload = _auto_reload if check_reload is None else check_reload
    if should_reload:
        reload_if_changed()

    parts = _split_prefix_core(word)
    if not parts:
        return None
    prefix, core = parts
    if "_" in core or not _WORD_CHAR_RE.match(core):
        return None

    with _lock:
        target = CORRECTIONS.get(core.lower())
        # Support custom keys that intentionally start with an apostrophe, like "'sup".
        if not target and prefix.endswith("'"):
            alt_core = "'" + core
            alt_target = CORRECTIONS.get(alt_core.lower())
            if alt_target:
                prefix = prefix[:-1]
                core = alt_core
                target = alt_target

    if not target:
        return None
    target = _apply_case(core, target)
    if target == core:
        return None
    return prefix, core, target
