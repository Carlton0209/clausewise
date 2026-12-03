"""Paragraph-label tracking for FAR text.

FAR paragraphs nest as (a) -> (1) -> (i) -> (A) -> (1 italic) -> (i italic).
The eCFR XML stores every paragraph as a flat <P> element, so the hierarchy
has to be reconstructed from the leading labels. The only ambiguity is a
single letter that is also a roman numeral (i, v, x, l, c); it is resolved
from context (are we inside a numbered paragraph? is it the next letter?).
"""

from __future__ import annotations

import re

LEADING_LABELS = re.compile(r"^\s*((?:\((?:[a-z]{1,2}|[A-Z]|\d{1,3}|[ivxlc]{1,6})\)\s?)+)")
TOKEN = re.compile(r"\(([A-Za-z0-9]+)\)")
INLINE_FIRST_CHILD = re.compile(r"[^()]{1,160}?[.—:]\s*\((1|i|A)\)\s")
ROMAN = re.compile(r"^(?=[ivxlc]+$)c{0,3}(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$")

LOWER, NUM, ROMAN_L, UPPER = 1, 2, 3, 4


def _roman_value(token: str) -> int:
    values = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}
    total = 0
    prev = 0
    for ch in reversed(token):
        v = values[ch]
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total


def _letter_value(token: str) -> int:
    # (a)=1 ... (z)=26, (aa)=27 ... (zz)=52 (FAR uses doubled letters past z)
    if len(token) == 2:
        return 26 + (ord(token[0]) - 96)
    return ord(token) - 96


class LabelTracker:
    """Tracks the current paragraph path, e.g. ['b', '1', 'i']."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        # stack of (level, token)
        self.stack: list[tuple[int, str]] = []
        # Definitions ("X means ...") are unlabeled paragraphs. Sub-items such as (1), (2)
        # under one definition must not leak into the next, so every definition truncates
        # the stack back to the depth at which the run of definitions started.
        self.def_base: int | None = None
        self.term: str = ""

    def start_definition(self, term: str) -> None:
        if self.def_base is None:
            self.def_base = len(self.stack)
        else:
            del self.stack[self.def_base:]
        self.term = term

    @property
    def path(self) -> list[str]:
        return [tok for _, tok in self.stack]

    def _current(self, level: int) -> str | None:
        for lvl, tok in self.stack:
            if lvl == level:
                return tok
        return None

    def _deepest_level(self) -> int:
        return self.stack[-1][0] if self.stack else 0

    def classify(self, token: str) -> int:
        if token.isdigit():
            return NUM
        if token.isupper():
            return UPPER
        is_roman = bool(ROMAN.match(token))
        is_letter = bool(re.fullmatch(r"[a-z]|([a-z])\1", token))
        if is_roman and not is_letter:
            return ROMAN_L  # e.g. "ii", "iv", "xii"
        if is_letter and not is_roman:
            return LOWER
        # Ambiguous single letter: i, v, x, l, c (or "ii"-style doubles, which are roman in practice)
        if len(token) == 2:
            return ROMAN_L
        cur_roman = self._current(ROMAN_L)
        cur_lower = self._current(LOWER)
        roman_successor = cur_roman is not None and _roman_value(token) == _roman_value(cur_roman) + 1
        letter_successor = (cur_lower is not None and _letter_value(token) == _letter_value(cur_lower) + 1) or (
            cur_lower is None and token == "a"
        )
        inside_num = self._deepest_level() >= NUM
        if roman_successor:
            return ROMAN_L
        if token == "i" and inside_num and cur_roman is None:
            # First roman child of a numbered paragraph, e.g. (b)(1)(i).
            # If we are already past (h) at the top level this is still the more
            # common reading inside a numbered paragraph.
            return ROMAN_L
        if letter_successor:
            return LOWER
        return ROMAN_L if inside_num else LOWER

    def push_labels(self, text: str) -> tuple[str, list[str]]:
        """Consume the leading labels of a paragraph. Returns (own_label, full_path)."""
        m = LEADING_LABELS.match(text)
        if not m:
            return "", self.path
        tokens = TOKEN.findall(m.group(1))
        # FAR style puts the first child label inline after a paragraph heading:
        #   "(b) Price analysis. (1) Price analysis is the process of ..."
        inline = INLINE_FIRST_CHILD.match(text[m.end():])
        if inline:
            tokens.append(inline.group(1))
        for tok in tokens:
            level = self.classify(tok)
            # pop everything at or below this level
            while self.stack and self.stack[-1][0] >= level:
                self.stack.pop()
            self.stack.append((level, tok))
        if self.def_base is not None and len(self.stack) <= self.def_base:
            self.def_base = None  # a sibling of the definitions' parent ends the run
            self.term = ""
        own = "".join(f"({t})" for t in tokens)
        return own, self.path


DEFINITION = re.compile(
    r"^(?!(?:The|This|These|Such|Each|Any|An?|In|For|If|When|Unless|Except)\b)"
    r"([A-Z][A-Za-z0-9 ,'()/&\-\u2019]{1,100}?)\s+(?:means|has the meaning)\b")


def definition_term(text: str) -> str | None:
    """Return the defined term if the paragraph is a FAR definition ("Offer means ...")."""
    if LEADING_LABELS.match(text):
        return None
    m = DEFINITION.match(text)
    return m.group(1).strip() if m else None


def path_to_label(path: list[str]) -> str:
    return "".join(f"({p})" for p in path)
