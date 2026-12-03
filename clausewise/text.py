"""Tokenization shared by BM25, extractive answering and the nested checks."""

from __future__ import annotations

import re

_TOKEN = re.compile(r"\d+(?:[.,\-]\d+)*|[a-z]+")
_DOLLAR = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|billion|thousand))?", re.I)
_SENT_SPLIT = re.compile(r"(?<=[.;:])\s+(?=[A-Z(])")

STOPWORDS = frozenset("""
a about above after again against all also am an and any are as at be because been before being below
between both but by can could did do does doing down during each either few for from further had has
have having he her here hers him his how i if in into is it its itself just may me might more most must
my no nor not now of off on once only or other our ours out over own per same shall she should so some
such than that the their theirs them then there these they this those through to too under until up upon
us very was we were what when where which while who whom why will with within would you your
far regulation section part subpart
""".split())


def stem(token: str) -> str:
    """Very light suffix stripping (keeps numbers and short tokens untouched)."""
    if token[0].isdigit() or len(token) <= 4:
        return token
    for _ in range(2):  # e.g. debriefings -> debriefing -> debrief
        changed = False
        for suffix, repl in (("ies", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
            if token.endswith(suffix) and len(token) - len(suffix) >= 3:
                if suffix == "s" and token.endswith("ss"):
                    break
                token = token[: len(token) - len(suffix)] + repl
                changed = True
                break
        if not changed:
            break
    if len(token) > 4 and token.endswith("e"):
        token = token[:-1]  # require / required / requires -> requir
    return token


def tokenize(text: str, drop_stopwords: bool = True) -> list[str]:
    out = []
    for raw in _TOKEN.findall(text.lower()):
        tok = raw.replace(",", "") if raw[0].isdigit() and "," in raw else raw
        if drop_stopwords and tok in STOPWORDS:
            continue
        out.append(stem(tok))
    return out


def content_terms(text: str) -> set[str]:
    return {t for t in tokenize(text) if len(t) > 2 or t[0].isdigit()}


_QUANTITY = re.compile(r"\$\s?\d|\b\d[\d,.]*\s?(?:percent|%|(?:calendar |business |working )?days?|weeks?|"
                       r"months?|years?|hours?)\b", re.I)


def quantities(text: str) -> list[str]:
    """Dollar amounts, percentages and time periods ("$2,000", "50 percent", "3 days")."""
    return [m.group(0) for m in _QUANTITY.finditer(text)]


def dollar_amounts(text: str) -> list[str]:
    return [normalize_dollar(m.group(0)) for m in _DOLLAR.finditer(text)]


def normalize_dollar(s: str) -> str:
    s = s.lower().replace("$", "").replace(" ", "").replace(",", "")
    mult = 1
    for word, m in (("billion", 1_000_000_000), ("million", 1_000_000), ("thousand", 1_000)):
        if s.endswith(word):
            s, mult = s[: -len(word)], m
    try:
        value = float(s) * mult
    except ValueError:
        return s
    return f"{value:.2f}"


def sentences(text: str) -> list[str]:
    parts: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if line:
            parts.extend(p.strip() for p in _SENT_SPLIT.split(line) if p.strip())
    return parts
