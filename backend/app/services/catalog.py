"""Catalog item matching (R3) and slot filling (R1), deterministic and testable."""
from __future__ import annotations

import re

from app.domain import CatalogItem, Variable

WORD_RE = re.compile(r"[a-z0-9]+")


def _score(text: str, item: CatalogItem) -> int:
    t = text.lower()
    words = set(WORD_RE.findall(t))
    score = 0
    for kw in item.keywords:
        kw = kw.lower()
        if " " in kw:
            score += 2 if kw in t else 0
        elif kw in words:
            score += 1
    if item.name.lower() in t:
        score += 3
    return score


def match_items(text: str, items: list[CatalogItem], top: int = 3) -> list[tuple[CatalogItem, int]]:
    scored = [(i, _score(text, i)) for i in items]
    scored = [s for s in scored if s[1] > 0]
    return sorted(scored, key=lambda s: -s[1])[:top]


def resolve_item(text: str, items: list[CatalogItem]) -> tuple[CatalogItem | None, list[CatalogItem]]:
    """Returns (item, []) when there is one clear winner, else (None, up to 3 options)."""
    matches = match_items(text, items)
    if not matches:
        return None, []
    if len(matches) == 1 or matches[0][1] > matches[1][1]:
        return matches[0][0], []
    return None, [m[0] for m in matches]


def parse_answer(var: Variable, text: str) -> str | None:
    """Map a free-text answer to a valid value. Returns None if not understood."""
    text = text.strip()
    if not text:
        return None
    if var.type == "choice":
        low = text.lower()
        if low.isdigit() and 1 <= int(low) <= len(var.choices):          # "2" -> second option
            return var.choices[int(low) - 1]
        hits = [c for c in var.choices if c.lower() in low]
        if not hits:
            return None
        longest = max(hits, key=len)                                       # "home office" beats "office"
        return longest if sum(1 for h in hits if len(h) == len(longest)) == 1 else None
    return text[:500]


def prefill(item: CatalogItem, text: str) -> dict[str, str]:
    """Fill choice variables that are clearly stated in the first message."""
    out = {}
    for v in item.user_variables:
        if v.type == "choice":
            ans = parse_answer(v, text)
            if ans and not text.strip().isdigit():
                out[v.name] = ans
    return out


def next_missing(item: CatalogItem, collected: dict[str, str]) -> Variable | None:
    """R1: ask for missing mandatory fields ONE at a time."""
    for v in item.user_variables:
        if v.mandatory and not collected.get(v.name):
            return v
    return None
