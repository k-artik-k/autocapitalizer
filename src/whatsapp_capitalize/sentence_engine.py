"""Platform-independent sentence capitalization and word-correction logic."""
from dataclasses import dataclass

from whatsapp_capitalize import autocorrect

NEUTRAL, START, AFTER_PUNCT = "neutral", "start", "after_punct"

VK_BACK, VK_RETURN = 0x08, 0x0D

# Tab, Esc, PgUp, PgDn, End, Home, arrows, Insert, Delete, Apps/Menu: the caret
# or editing mode may have jumped, so we no longer know where we are.
NAV_KEYS = {0x09, 0x1B, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5D}

# A period after these does NOT end a sentence.
ABBREVIATIONS = {
    "e.g.", "i.e.", "mr.", "mrs.", "ms.", "dr.", "prof.", "sr.", "jr.",
    "st.", "vs.", "etc.", "approx.", "no.", "fig.", "inc.", "ltd.", "co.",
    "p.s.", "a.m.", "p.m.", "u.s.", "u.k.",
}

OPENERS = set("\"'([{\u00bf\u00a1\u201c\u2018")   # allowed between ". " and the first letter
CLOSERS = set("\"')]}\u201d\u2019")               # allowed between "." and the space
# Period is intentionally NOT here so domains/filenames/abbreviations (dont.com,
# im.jpg, i.e.) are never mangled mid-word. A trailing period before space/Enter
# is handled by Typist.process().
BOUNDARY_CHARS = set(" ,!?;:")


@dataclass
class Fix:
    prefix: str
    original: str
    replacement: str
    suffix: str = ""          # punctuation kept between replacement and the trailing space
    orig_state: str = NEUTRAL
    orig_hard: bool = False
    orig_seg_len: int = 0
    orig_seg_kind: bool = True


@dataclass
class Plan:
    """Swallow the real key and instead: press Backspace N times, type text, then press vk_after."""
    backspaces: int = 0
    text: str = ""
    vk_after: int = 0


def _strip_openers(word):
    idx = 0
    while idx < len(word) and word[idx] in OPENERS:
        idx += 1
    return word[idx:]


def _split_trailing_period(word):
    """If word ends with a single '.' (optionally followed by closer quotes/parens),
    return (stem, suffix). Returns None for ellipses or words without a trailing period."""
    close_start = len(word)
    while close_start > 0 and word[close_start - 1] in CLOSERS:
        close_start -= 1
    if close_start == 0 or word[close_start - 1] != ".":
        return None
    if close_start >= 2 and word[close_start - 2] == ".":
        return None  # ellipsis like ".." or "..."
    if _strip_openers(word[:close_start]).lower() in ABBREVIATIONS:
        return None
    return word[:close_start - 1], word[close_start - 1:]


class SentenceTracker:
    def __init__(self):
        self.reset()

    def reset(self):
        """Call when focus enters a target app: assume an empty message box."""
        self.state = START
        self.hard = True          # True = start of box/line, False = after ". "
        self.word = ""            # what is on screen since the last space
        self.seg_len = 0          # chars typed since the last capital we applied
        self.seg_kind = True      # the 'hard' flag to restore if all of them get deleted
        self.last_fix = None      # the autocorrect we just did (Backspace undoes it)
        self.blocked_word = ""    # a word the user un-corrected; don't fix it again

    def apply_fix(self, n, replacement):
        """The last n chars of the current word were replaced on screen."""
        new = self.word[:-n] + replacement
        self.word = new.rsplit(" ", 1)[-1]
        if self.seg_len:
            self.seg_len += len(replacement) - n

    def undo_fix(self):
        fix, self.last_fix = self.last_fix, None
        if fix:
            self.word = fix.prefix + fix.original + fix.suffix
            self.blocked_word = self.word
            self.state = fix.orig_state
            self.hard = fix.orig_hard
            self.seg_len = fix.orig_seg_len
            self.seg_kind = fix.orig_seg_kind

    def feed(self, vk, ch, combo=False, capitalize=True):
        """
        Process one key press.
        vk         - virtual key code
        ch         - the character this key produces right now ("" if none)
        combo      - True if Ctrl/Win (or Cmd on macOS) is held (shortcut, not typing)
        capitalize - False = still track sentences but never ask for an uppercase letter
        Returns the replacement uppercase string if `ch` should be replaced, else None.
        """
        self.last_fix = None

        if combo or vk in NAV_KEYS:
            self.state, self.word, self.seg_len, self.blocked_word = NEUTRAL, "", 0, ""
            return None

        if vk == VK_RETURN:                       # message sent, or Shift+Enter newline
            self.state, self.hard, self.word, self.seg_len = START, True, "", 0
            self.blocked_word = ""
            return None

        if vk == VK_BACK:
            self.word = self.word[:-1]
            if self.seg_len:
                self.seg_len -= 1
                if self.seg_len == 0:             # deleted everything since our capital
                    self.state, self.hard = START, self.seg_kind
                else:
                    self.state = NEUTRAL
            elif not (self.state == START and self.hard):
                self.state = NEUTRAL
            return None

        if not ch or not ch.isprintable():
            return None

        if self.seg_len:
            self.seg_len += len(ch)

        if ch == " ":
            if self.state == AFTER_PUNCT:
                self.state, self.hard = START, False
            self.word, self.blocked_word = "", ""
            return None

        if ch in ".?!":
            ends_sentence = True
            if ch == ".":
                ellipsis = self.word.endswith(".")
                candidate = _strip_openers(self.word + ch).lower()
                abbreviation = candidate in ABBREVIATIONS
                ends_sentence = not (ellipsis or abbreviation)
            self.word += ch
            self.state = AFTER_PUNCT if ends_sentence else NEUTRAL
            return None

        if self.state == AFTER_PUNCT and ch in CLOSERS:   # e.g.  He said "ok."
            self.word += ch
            return None

        if self.state == START and ch.isalpha():
            upper = ch.upper() if capitalize else ch
            self.seg_len, self.seg_kind = len(upper), self.hard
            self.state = NEUTRAL
            self.word += upper
            return upper if upper != ch else None

        self.word += ch
        if self.state == START and ch in OPENERS:
            return None
        self.state = NEUTRAL
        return None


class Typist:
    """Tracker + autocorrect. process() says what to do about each key press."""

    # Larger than autocorrect.MAX_VALUE_LEN (120) + trailing punctuation + space
    # so undo can always delete any valid custom replacement completely.
    MAX_BACKSPACES = 128

    def __init__(self):
        self.t = SentenceTracker()
        self.capitalize = True     # tray switch: capital at sentence start
        self.fix_words = True      # tray switch: let's / don't / I'm ...

    def reset(self):
        self.t.reset()

    def lose_track(self):
        """Forget everything typed so far (left the app, paused, clicked, or injected input)."""
        t = self.t
        t.state, t.word, t.seg_len, t.blocked_word, t.last_fix = NEUTRAL, "", 0, "", None

    def _find_fix(self, vk, ch):
        t = self.t
        if ch in BOUNDARY_CHARS or vk == VK_RETURN:
            found = autocorrect.fix_for(t.word)
            if found:
                return found, ""
        # Deferred period fix: only runs on Space/Enter so domains (dont.com),
        # filenames (im.jpg) and abbreviations (i.e.) are left alone.
        if ch == " " or vk == VK_RETURN:
            split = _split_trailing_period(t.word)
            if split:
                stem, suffix = split
                found = autocorrect.fix_for(stem)
                if found:
                    return found, suffix
        return None

    def process(self, vk, ch, combo=False):
        """Returns None to let the key through, or a Plan to carry out instead."""
        t = self.t

        # Backspace right after an autocorrected word + space = undo the correction.
        fix = t.last_fix
        if vk == VK_BACK and fix and not combo:
            t.undo_fix()
            return Plan(
                backspaces=len(fix.replacement) + len(fix.suffix) + 1,
                text=fix.original + fix.suffix,
            )

        # Finishing a word: maybe fix it first.
        finishing = not combo and (ch in BOUNDARY_CHARS or vk == VK_RETURN)
        if self.fix_words and finishing and t.word and t.word != t.blocked_word:
            result = self._find_fix(vk, ch)
            if result:
                (prefix, core, replacement), suffix = result
                replace_len = len(core) + len(suffix)
                if (
                    replace_len <= self.MAX_BACKSPACES
                    and len(replacement) + len(suffix) + 1 <= self.MAX_BACKSPACES
                ):
                    orig_state, orig_hard = t.state, t.hard
                    orig_seg_len, orig_seg_kind = t.seg_len, t.seg_kind
                    t.apply_fix(replace_len, replacement + suffix)
                    t.feed(vk, ch, combo)
                    if ch == " ":
                        t.last_fix = Fix(
                            prefix=prefix,
                            original=core,
                            replacement=replacement,
                            suffix=suffix,
                            orig_state=orig_state,
                            orig_hard=orig_hard,
                            orig_seg_len=orig_seg_len,
                            orig_seg_kind=orig_seg_kind,
                        )
                    if vk == VK_RETURN:
                        return Plan(replace_len, replacement + suffix, VK_RETURN)
                    return Plan(replace_len, replacement + suffix + ch)

        upper = t.feed(vk, ch, combo, self.capitalize)
        if upper is not None:
            return Plan(text=upper)
        return None
